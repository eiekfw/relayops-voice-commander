"""
RelayOps FastAPI Server — Twilio ConversationRelay Webhook, WebSocket Engine,
Procedural Audio Cues, PagerDuty/Datadog Alert Webhook, SHA-256 Audit Verification,
Live SSE Dispatch Console, and Outbound Pager API.
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.audio_cues import get_audio_cue
from app.config import settings
from app.incident_engine import SCENARIOS, engine
from app.live_integrations import probe_live_endpoint_sync
from app.relay_ws import handle_relay_websocket
from app.store import init_db, list_audit_entries, list_postmortems, verify_audit_chain
from app.twilio_bridge import (
    build_conversation_relay_twiml,
    build_welcome_greeting,
    trigger_outbound_page,
    validate_twilio_signature,
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

sse_queues: set[asyncio.Queue[tuple[str, dict[str, Any]]]] = set()
active_calls: dict[str, dict[str, Any]] = {}
security_telemetry: dict[str, Any] = {"lastTwilioSigVerified": None, "verifiedCount": 0}


def broadcast_event(event_type: str, payload: dict[str, Any]) -> None:
    for q in list(sse_queues):
        try:
            q.put_nowait((event_type, payload))
        except asyncio.QueueFull:
            pass


async def _metrics_ticker() -> None:
    while True:
        await asyncio.sleep(4)
        snap = engine.tick_metrics()
        broadcast_event("incident_state", {"callSid": "TICK", "source": "monitor", "state": snap})


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    ticker = asyncio.create_task(_metrics_ticker())
    try:
        yield
    finally:
        ticker.cancel()


app = FastAPI(title="RelayOps — Autonomous Voice Incident Commander", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.api_route("/health", methods=["GET", "HEAD"])
async def health():
    chain = verify_audit_chain()
    return {
        "status": "ok",
        "service": "RelayOps: Autonomous Voice Incident Commander",
        "geminiEnabled": bool(settings.gemini_api_key),
        "geminiModel": settings.gemini_model,
        "twilioConfigured": settings.twilio_configured,
        "twilioPhoneNumber": settings.twilio_phone_number or None,
        "signatureValidationEnabled": settings.twilio_validate_signature,
        "auditChainValid": chain["valid"],
        "auditEntries": chain["checkedEntries"],
        "activeIncident": engine.state["incidentId"],
        "incidentStatus": engine.state["status"],
        "activeCalls": len(active_calls),
    }


@app.api_route("/api/audio/{cue_name}", methods=["GET", "HEAD"])
async def serve_audio_cue(cue_name: str):
    wav = get_audio_cue(cue_name)
    if not wav:
        raise HTTPException(status_code=404, detail="Unknown audio cue")
    return Response(
        content=wav,
        media_type="audio/wav",
        headers={
            "Content-Length": str(len(wav)),
            "Cache-Control": "public, max-age=86400",
        },
    )


@app.api_route("/twiml", methods=["GET", "POST"])
async def twiml_webhook(request: Request):
    public_base = settings.resolve_public_http_base(dict(request.headers))
    form_data: dict[str, str] = {}
    if request.method == "POST":
        raw_form = await request.form()
        form_data = {k: str(v) for k, v in raw_form.items()}
        sig = request.headers.get("x-twilio-signature")
        full_url = f"{public_base}{request.url.path}"
        if request.url.query:
            full_url += f"?{request.url.query}"
        valid = validate_twilio_signature(full_url, form_data, sig)
        if not valid:
            security_telemetry["lastTwilioSigVerified"] = False
            return PlainTextResponse("Invalid Twilio signature", status_code=403)
        if settings.twilio_validate_signature and sig:
            security_telemetry["lastTwilioSigVerified"] = True
            security_telemetry["verifiedCount"] += 1

    mode = request.query_params.get("mode", "inbound")
    caller = request.query_params.get("caller") or form_data.get("From") or "oncall-engineer"
    call_sid = form_data.get("CallSid") or ""
    xml = build_conversation_relay_twiml(
        public_http_base=public_base,
        caller_id=caller,
        call_sid=call_sid,
        mode=mode,
    )
    return PlainTextResponse(xml, media_type="text/xml; charset=utf-8")


@app.websocket("/ws/relay")
async def relay_ws_endpoint(websocket: WebSocket):
    await handle_relay_websocket(websocket, broadcast_event, active_calls)


@app.get("/api/events")
async def sse_events(request: Request):
    q: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=100)
    sse_queues.add(q)

    async def event_generator():
        try:
            init_payload = {
                "state": engine.snapshot(),
                "audit": list_audit_entries(20),
                "postmortems": list_postmortems(5),
                "activeCalls": list(active_calls.values()),
            }
            yield f"event: init\ndata: {json.dumps(init_payload)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    etype, data = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"event: {etype}\ndata: {json.dumps(data)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            sse_queues.discard(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.get("/api/status")
async def api_status(request: Request):
    public_base = settings.resolve_public_http_base(dict(request.headers))
    return {
        "service": "RelayOps",
        "publicHttpBase": public_base,
        "twimlWebhookUrl": f"{public_base}/twiml",
        "geminiEnabled": bool(settings.gemini_api_key),
        "geminiModel": settings.gemini_model,
        "twilioConfigured": settings.twilio_configured,
        "twilioPhoneNumber": settings.twilio_phone_number or None,
        "signatureValidationEnabled": settings.twilio_validate_signature,
        "securityTelemetry": security_telemetry,
        "requiresPasskey": bool(settings.outbound_page_passkey),
        "welcomeGreeting": build_welcome_greeting("inbound"),
        "scenarios": [
            {"key": k, "incidentId": v["incidentId"], "severity": v["severity"], "title": v["title"]}
            for k, v in SCENARIOS.items()
        ],
        "state": engine.snapshot(),
        "audit": list_audit_entries(20),
        "auditChain": verify_audit_chain(),
        "postmortems": list_postmortems(5),
        "activeCalls": list(active_calls.values()),
    }


@app.post("/api/incidents/trigger")
async def trigger_incident(request: Request):
    body = await request.json()
    scenario_key = str(body.get("scenario") or "checkout_502")
    snap = engine.trigger_scenario(scenario_key, actor="war-room-ui")
    broadcast_event("incident_state", {"callSid": "RESET", "source": "war-room", "state": snap})
    broadcast_event("audit_refresh", {"audit": list_audit_entries(20)})
    return {"ok": True, "state": snap, "welcomeGreeting": build_welcome_greeting("inbound")}


@app.post("/api/webhooks/alert")
async def alert_webhook(request: Request):
    """PagerDuty / Datadog / Alertmanager compatible webhook that opens a live incident and optionally pages on-call."""
    body = await request.json()
    snap = engine.trigger_custom_webhook_alert(body)
    broadcast_event("incident_state", {"callSid": "WEBHOOK", "source": "webhook", "state": snap})
    broadcast_event("audit_refresh", {"audit": list_audit_entries(20)})

    page_result = None
    page_phone = body.get("pagePhone")
    if page_phone and settings.twilio_configured:
        public_base = settings.resolve_public_http_base(dict(request.headers))
        try:
            page_result = trigger_outbound_page(page_phone, public_base, body.get("engineerName"))
        except Exception as exc:
            page_result = {"error": str(exc)}

    return {"ok": True, "state": snap, "pageResult": page_result}


@app.post("/api/webhooks/notify-config")
async def set_notify_webhook(request: Request):
    body = await request.json()
    url = str(body.get("webhookUrl") or "").strip()
    engine.set_notify_webhook(url)
    broadcast_event("incident_state", {"callSid": "CFG", "source": "war-room", "state": engine.snapshot()})
    return {"ok": True, "notifyWebhookUrl": engine.state.get("notifyWebhookUrl", "")}


@app.post("/api/probe")
async def api_probe_endpoint(request: Request):
    body = await request.json()
    url = str(body.get("url") or "").strip()
    res = await asyncio.to_thread(probe_live_endpoint_sync, url)
    engine.record_probe_result(res)
    broadcast_event("incident_state", {"callSid": "PROBE", "source": "war-room", "state": engine.snapshot()})
    broadcast_event("audit_refresh", {"audit": list_audit_entries(20)})
    return res


@app.post("/api/page-oncall")
async def page_oncall(request: Request):
    body = await request.json()
    if settings.outbound_page_passkey and body.get("passkey") != settings.outbound_page_passkey:
        raise HTTPException(status_code=401, detail="Invalid passkey")
    public_base = settings.resolve_public_http_base(dict(request.headers))
    try:
        res = trigger_outbound_page(
            to_number=str(body.get("phoneNumber") or ""),
            public_http_base=public_base,
            engineer_name=body.get("engineerName"),
        )
        return {"ok": True, **res}
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


@app.get("/api/audit")
async def get_audit():
    return {
        "audit": list_audit_entries(30),
        "auditChain": verify_audit_chain(),
        "postmortems": list_postmortems(10),
    }


@app.get("/api/audit/verify")
async def get_audit_verify():
    return verify_audit_chain()


@app.get("/api/postmortem/latest.md")
async def download_postmortem_md():
    md = engine.format_postmortem_markdown()
    inc_id = engine.state.get("incidentId", "INC-4092")
    return PlainTextResponse(
        md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="postmortem-{inc_id}.md"'},
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)

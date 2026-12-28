"""
Twilio ConversationRelay bidirectional WebSocket protocol handler for RelayOps.
Handles: setup, prompt, interrupt (with context pruning), dtmf (dynamic 2FA OTP & backup PIN gate,
language cycle), streaming text, procedural audio `play` cues, `language` switching,
graceful `end` call termination, and outbound Postmortem webhooks.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import WebSocket, WebSocketDisconnect

from app.config import settings
from app.gemini_agent import generate_sre_turn
from app.incident_engine import engine
from app.live_integrations import dispatch_postmortem_webhook
from app.store import add_audit_entry

_HANGUP_RE = re.compile(
    r"(hang\s*up|end\s*(the\s*)?call|disconnect|all\s*clear|dismiss|goodbye|\bbye\b|"
    r"掛斷|掛電話|掛掉|結束通話|可以掛了|掰掰|拜拜|再見|切って|通話終了|終了して)",
    re.IGNORECASE,
)


def _is_hangup_intent(text: str) -> bool:
    return bool(_HANGUP_RE.search(text or ""))


async def handle_relay_websocket(
    websocket: WebSocket,
    broadcast_event: Callable[[str, dict[str, Any]], None],
    active_calls: dict[str, dict[str, Any]],
) -> None:
    await websocket.accept()

    call_sid = f"SIM-{int(time.time())}"
    caller_id = "oncall-browser"
    source = "twilio"
    public_http_base = settings.resolve_public_http_base(dict(websocket.headers))
    current_task: asyncio.Task | None = None
    cancel_event = asyncio.Event()
    last_spoken = ""

    async def send_frame(frame: dict[str, Any]) -> None:
        await websocket.send_text(json.dumps(frame))
        broadcast_event(
            "relay_frame",
            {
                "direction": "OUTBOUND",
                "callSid": call_sid,
                "ts": datetime.now(timezone.utc).isoformat(),
                "frame": frame,
            },
        )

    async def send_play_cue(cue_name: str, interruptible: bool = False) -> None:
        if not cue_name:
            return
        url = f"{public_http_base.rstrip('/')}/api/audio/{cue_name}.wav"
        await send_frame(
            {
                "type": "play",
                "source": url,
                "loop": 1,
                "preemptible": False,
                "interruptible": interruptible,
            }
        )

    async def send_language(lang_code: str) -> None:
        profile = settings.voices.get(lang_code, settings.voices["en-US"])
        await send_frame(
            {
                "type": "language",
                "ttsLanguage": profile.code,
                "transcriptionLanguage": profile.stt_lang,
            }
        )

    async def send_end(handoff_data: dict[str, Any]) -> None:
        await send_frame(
            {
                "type": "end",
                "handoffData": json.dumps(handoff_data),
            }
        )

    async def speak_direct(text: str) -> None:
        nonlocal last_spoken
        if not text:
            return
        last_spoken = text
        lang = engine.state.get("language", "en-US")
        engine.record_turn("assistant", text)
        await send_frame(
            {
                "type": "text",
                "token": text,
                "last": True,
                "lang": lang,
                "interruptible": True,
            }
        )
        broadcast_event(
            "transcript",
            {
                "callSid": call_sid,
                "role": "assistant",
                "speaker": "RELAYOPS",
                "language": lang,
                "text": text,
                "ts": datetime.now(timezone.utc).isoformat(),
            },
        )

    def emit_state() -> None:
        broadcast_event(
            "incident_state",
            {
                "callSid": call_sid,
                "source": source,
                "state": engine.snapshot(),
                "ts": datetime.now(timezone.utc).isoformat(),
            },
        )

    async def maybe_dispatch_webhook(postmortem: dict[str, Any] | None) -> None:
        url = engine.state.get("notifyWebhookUrl") or ""
        if not url or not postmortem:
            return
        res = await dispatch_postmortem_webhook(url, engine.state, postmortem)
        engine.state["lastWebhookResult"] = res
        add_audit_entry(
            engine.state["incidentId"],
            "relayops-webhook",
            "WEBHOOK_POSTMORTEM",
            "OK" if res.get("ok") else "WARN",
            f"Dispatched postmortem to {url[:60]} -> HTTP {res.get('statusCode', 'ERR')}",
        )
        engine.persist()
        emit_state()

    def cancel_active_turn() -> None:
        nonlocal current_task
        cancel_event.set()
        if current_task and not current_task.done():
            current_task.cancel()
        current_task = None

    async def run_prompt_turn(user_text: str, turn_cancel: asyncio.Event) -> None:
        nonlocal last_spoken
        started = time.perf_counter()
        ttft_ms: int | None = None
        acc = ""
        last_spoken = ""

        pending_lang: list[str] = []
        pending_cues: list[str] = []
        pending_end: list[dict[str, Any]] = []

        async def flush_side_effects() -> None:
            while pending_cues:
                await send_play_cue(pending_cues.pop(0))
            while pending_lang:
                await send_language(pending_lang.pop(0))

        async def on_token(token: str, is_last: bool) -> None:
            nonlocal ttft_ms, acc, last_spoken
            if turn_cancel.is_set():
                return
            if ttft_ms is None:
                ttft_ms = int((time.perf_counter() - started) * 1000)
                engine.state["stats"]["lastTtftMs"] = ttft_ms
            await flush_side_effects()
            if token or is_last:
                acc += token
                last_spoken = acc.strip()
                await send_frame(
                    {
                        "type": "text",
                        "token": token,
                        "last": is_last,
                        "lang": engine.state.get("language", "en-US"),
                        "interruptible": True,
                    }
                )

        def on_tool(evt: dict[str, Any]) -> None:
            broadcast_event(
                "tool_call",
                {
                    "callSid": call_sid,
                    "ts": datetime.now(timezone.utc).isoformat(),
                    **evt,
                },
            )
            emit_state()

        def on_language(lang_code: str) -> None:
            pending_lang.append(lang_code)
            emit_state()

        def on_cue(cue_name: str) -> None:
            pending_cues.append(cue_name)

        def on_end_call(handoff: dict[str, Any]) -> None:
            pending_end.append(handoff)

        result = await generate_sre_turn(
            eng=engine,
            user_text=user_text,
            cancel_event=turn_cancel,
            on_token=on_token,
            on_tool=on_tool,
            on_language=on_language,
            on_cue=on_cue,
            on_end_call=on_end_call,
            on_error=lambda err: broadcast_event(
                "system_log",
                {"level": "warn", "message": f"Gemini fallback: {err}", "ts": datetime.now(timezone.utc).isoformat()},
            ),
        )

        if not turn_cancel.is_set() and result.get("fullText"):
            engine.record_turn("assistant", result["fullText"])
            broadcast_event(
                "transcript",
                {
                    "callSid": call_sid,
                    "role": "assistant",
                    "speaker": "RELAYOPS",
                    "language": engine.state.get("language", "en-US"),
                    "text": result["fullText"],
                    "latencyMs": ttft_ms,
                    "mode": result.get("mode", "gemini-stream"),
                    "ts": datetime.now(timezone.utc).isoformat(),
                },
            )

        # Deterministic multilingual hangup guard so EN/zh-TW/ja-JP dismissal ALWAYS closes cleanly
        if not turn_cancel.is_set() and not pending_end and _is_hangup_intent(user_text):
            pending_end.append(
                {
                    "incidentId": engine.state["incidentId"],
                    "status": engine.state["status"],
                    "reason": f"Voice hangup intent detected: {user_text[:60]}",
                    "errorRatePct": engine.state["errorRatePct"],
                }
            )

        if not turn_cancel.is_set() and pending_end:
            handoff = pending_end.pop(0)
            await send_play_cue("disconnect")
            add_audit_entry(
                engine.state["incidentId"],
                engine.state.get("engineerName") or "oncall-voice",
                "CALL_ENDED_GRACEFUL",
                "OK",
                f"Twilio ConversationRelay end frame dispatched ({handoff.get('reason', 'completed')})",
            )
            emit_state()
            # Give Twilio ConversationRelay time to finish speaking the farewell + disconnect cue before ending <Connect>
            spoken_len = len(result.get("fullText") or "")
            wait_sec = 0.05 if source == "browser-simulator" else max(2.2, min(4.2, spoken_len * 0.085))
            await asyncio.sleep(wait_sec)
            if not turn_cancel.is_set():
                await send_end(handoff)
            return
        emit_state()

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except Exception:
                continue

            broadcast_event(
                "relay_frame",
                {
                    "direction": "INBOUND",
                    "callSid": call_sid,
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "frame": msg,
                },
            )

            mtype = msg.get("type")

            if mtype == "setup":
                custom = msg.get("customParameters") or {}
                call_sid = msg.get("callSid") or custom.get("initialCallSid") or call_sid
                caller_id = custom.get("callerId") or msg.get("from") or caller_id
                if custom.get("publicHttpBase"):
                    public_http_base = str(custom["publicHttpBase"]).rstrip("/")
                source = "browser-simulator" if custom.get("source") == "browser-simulator" else "twilio"
                active_calls[call_sid] = {
                    "callSid": call_sid,
                    "callerId": caller_id,
                    "source": source,
                    "startedAt": datetime.now(timezone.utc).isoformat(),
                }
                broadcast_event(
                    "call_connected",
                    {
                        "callSid": call_sid,
                        "callerId": caller_id,
                        "source": source,
                        "state": engine.snapshot(),
                        "ts": datetime.now(timezone.utc).isoformat(),
                    },
                )
                emit_state()

            elif mtype == "prompt":
                if msg.get("last") is False:
                    continue
                user_text = str(msg.get("voicePrompt") or "").strip()
                if not user_text:
                    continue
                cancel_active_turn()
                cancel_event = asyncio.Event()
                engine.record_turn("user", user_text)
                broadcast_event(
                    "transcript",
                    {
                        "callSid": call_sid,
                        "role": "user",
                        "speaker": "ENGINEER",
                        "text": user_text,
                        "ts": datetime.now(timezone.utc).isoformat(),
                    },
                )
                current_task = asyncio.create_task(run_prompt_turn(user_text, cancel_event))

            elif mtype == "interrupt":
                was_running = current_task is not None and not current_task.done()
                cancel_active_turn()
                heard = str(msg.get("utteranceUntilInterrupt") or last_spoken[:55]).strip()
                if was_running and last_spoken:
                    engine.record_turn("assistant", f"{heard}... [INTERRUPTED BY ENGINEER]", interrupted=True)
                    engine.state["stats"]["bargeIns"] += 1
                    engine.persist()
                else:
                    engine.prune_interrupted_turn(heard)
                broadcast_event(
                    "barge_in",
                    {
                        "callSid": call_sid,
                        "utteranceUntilInterrupt": heard,
                        "bargeIns": engine.state["stats"]["bargeIns"],
                        "ts": datetime.now(timezone.utc).isoformat(),
                    },
                )
                emit_state()

            elif mtype == "dtmf":
                digit = str(msg.get("digit") or "").strip()
                if not digit:
                    continue
                cancel_active_turn()
                res = engine.process_dtmf(digit)
                broadcast_event(
                    "dtmf",
                    {
                        "callSid": call_sid,
                        "digit": digit,
                        "result": res,
                        "ts": datetime.now(timezone.utc).isoformat(),
                    },
                )
                if res["action"] == "LANGUAGE_SWITCH":
                    await send_play_cue("lang")
                    await send_language(res["language"])
                    spoken = {
                        "zh-TW": f"已切換至繁體中文。目前事故 {engine.state['incidentId']}，錯誤率 {engine.state['errorRatePct']}%。",
                        "ja-JP": f"日本語に切り替えました。現在インシデント {engine.state['incidentId']}、エラー率 {engine.state['errorRatePct']}% です。",
                    }.get(
                        res["language"],
                        f"Switched to English. Incident {engine.state['incidentId']} error rate is {engine.state['errorRatePct']} percent.",
                    )
                    await speak_direct(spoken)
                elif res["action"] == "STATUS_BRIEF":
                    await speak_direct(res.get("message", ""))
                elif res["action"] == "PIN_EVALUATED":
                    await send_play_cue("approved" if res.get("ok") else "denied")
                    await speak_direct(res.get("message", ""))
                    if res.get("ok") and res.get("postmortem"):
                        asyncio.create_task(maybe_dispatch_webhook(res["postmortem"]))
                emit_state()

    except WebSocketDisconnect:
        pass
    finally:
        cancel_active_turn()
        active_calls.pop(call_sid, None)
        broadcast_event(
            "call_ended",
            {
                "callSid": call_sid,
                "source": source,
                "state": engine.snapshot(),
                "ts": datetime.now(timezone.utc).isoformat(),
            },
        )

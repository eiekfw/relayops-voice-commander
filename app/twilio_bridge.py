"""
Twilio TwiML <ConversationRelay> builder, request validator, and Outbound On-Call Pager.
"""
from __future__ import annotations

import re
from urllib.parse import urlencode
from xml.sax.saxutils import escape

from twilio.request_validator import RequestValidator
from twilio.rest import Client

from app.config import settings
from app.incident_engine import engine


def build_welcome_greeting(mode: str = "inbound") -> str:
    st = engine.state
    if st["status"] == "RESOLVED":
        return (
            f"RelayOps incident commander online. {st['incidentId']} on {st['service']} is currently resolved "
            f"with error rate at {st['errorRatePct']} percent. Ask for the postmortem summary, or trigger a new incident from the war room."
        )
    prefix = "Priority zero page from RelayOps!" if mode == "outbound" else "RelayOps incident commander connected."
    return (
        f"{prefix} {st['incidentId']}: {st['title']} on {st['service']}. "
        f"Error rate is {st['errorRatePct']} percent since deploy {st['currentVersion']}. "
        f"Ask me for logs, root cause, or tell me to arm a rollback."
    )


def build_conversation_relay_twiml(
    public_http_base: str,
    caller_id: str = "oncall-engineer",
    call_sid: str = "",
    mode: str = "inbound",
) -> str:
    ws_url = f"{settings.http_to_ws(public_http_base)}/ws/relay"
    greeting = build_welcome_greeting(mode=mode)
    primary = settings.voices["en-US"]

    language_tags = "\n".join(
        f'      <Language code="{escape(v.code)}" ttsProvider="{escape(v.tts_provider)}" '
        f'voice="{escape(v.voice)}" transcriptionProvider="{escape(settings.stt_provider)}" '
        f'speechModel="{escape(settings.stt_model)}" />'
        for v in settings.voices.values()
    )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <ConversationRelay
      url="{escape(ws_url)}"
      welcomeGreeting="{escape(greeting)}"
      welcomeGreetingInterruptible="any"
      dtmfDetection="true"
      interruptible="any"
      interruptSensitivity="medium"
      preemptible="true"
      ttsProvider="{escape(primary.tts_provider)}"
      voice="{escape(primary.voice)}"
      transcriptionProvider="{escape(settings.stt_provider)}"
      speechModel="{escape(settings.stt_model)}">
{language_tags}
      <Parameter name="callerId" value="{escape(caller_id)}" />
      <Parameter name="mode" value="{escape(mode)}" />
      <Parameter name="initialCallSid" value="{escape(call_sid)}" />
    </ConversationRelay>
  </Connect>
</Response>"""


def validate_twilio_signature(full_url: str, form_params: dict[str, str], signature: str | None) -> bool:
    if not settings.twilio_validate_signature or not settings.twilio_auth_token:
        return True
    if not signature:
        return False
    validator = RequestValidator(settings.twilio_auth_token)
    return validator.validate(full_url, form_params, signature)


def trigger_outbound_page(to_number: str, public_http_base: str, engineer_name: str | None = None) -> dict:
    if not settings.twilio_configured:
        raise ValueError(
            "Twilio credentials (TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_PHONE_NUMBER) are not configured yet. "
            "Use the built-in Browser Voice Simulator or set Twilio env vars."
        )
    cleaned = str(to_number or "").strip()
    if not re.match(r"^\+[1-9]\d{6,14}$", cleaned):
        raise ValueError("Phone number must be in E.164 format (e.g. +14155551234 or +886912345678).")

    if engineer_name:
        engine.state["engineerName"] = engineer_name.strip()[:32]
        engine.persist()

    client = Client(settings.twilio_account_sid, settings.twilio_auth_token)
    params = {"mode": "outbound", "caller": cleaned}
    call = client.calls.create(
        to=cleaned,
        from_=settings.twilio_phone_number,
        url=f"{public_http_base}/twiml?{urlencode(params)}",
        method="POST",
    )
    return {
        "callSid": call.sid,
        "to": cleaned,
        "from": settings.twilio_phone_number,
        "status": call.status,
    }

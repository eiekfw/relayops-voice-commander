# RelayOps — Hands-Free Autonomous Voice Incident Commander

**A sub-second Twilio ConversationRelay × Google Gemini 3.5 Flash-Lite Voice AI Agent that pages on-call SREs, diagnoses production outages & probes live external URLs hands-free, enforces dynamic out-of-band 2FA phone-keypad (DTMF) authorization with hardware `play` audio cues, logs a cryptographic SHA-256 audit hash chain, and dispatches real postmortem webhooks.**

> *Built for the [Twilio Voice AI Hackathon](https://twilio.devpost.com/) — Track 1: The Voice AI Agent.*
> - **Live Dispatch Console**: https://relayops-voice-commander.onrender.com
> - **Live Twilio Hotline (24/7)**: **`+1 (928) 764-8753`** (`+19287648753`)

![RelayOps Architecture](./docs/architecture.svg)

---

## Why RelayOps?

Getting paged at 3:00 AM while driving, half-asleep, or away from your laptop shouldn't force you to squint at Datadog graphs on a tiny screen while production checkout burns $11,400/minute.

**RelayOps** turns a regular phone call into a **safety-gated SRE Incident Commander** paired with an **Anodized Telecom Dispatch Console** inspired by Braun industrial instrumentation and aviation EICAS switchboards:

1. **Sub-Second Streaming Voice + 10 Live SRE Tools**: Uses true token streaming (`generate_content_stream`) with minimal-latency thinking config on Google Gemini 3.5 Flash-Lite, Deepgram SRE domain `hints`, and version/decimal-safe sentence chunking (`v4.18.2`, `68.4%`) across 10 real tools—including **`probe_live_endpoint`** (real SSRF-safe HTTP/HTTPS health probe against any public URL!) and **`end_incident_call`** (graceful Twilio `end` call termination).
2. **Full Twilio ConversationRelay Primitive Stack**:
   - `setup`, `prompt`, `interrupt` (async cancel + `utteranceUntilInterrupt` context pruning)
   - `dtmf` (physical phone keypad 2FA authorization + `*` multilingual switching + `0` brief)
   - `play` (original pure-Python synthesized 8 kHz 16-bit PCM WAV hardware dispatch cues: `armed.wav`, `approved.wav`, `denied.wav`, `lang.wav`, `probe.wav`)
   - `language` (live mid-call TTS/STT switching across `en-US`, `zh-TW`, and `ja-JP`)
   - `end` (graceful call wrap-up with `handoffData`) + `X-Twilio-Signature` HMAC validation
3. **Dynamic Out-of-Band 2FA Phone-Keypad Gate**: Production mutations are **never** executed blindly on voice alone. Arming a rollback generates a fresh **random 4-digit OTP challenge code** on the Dispatch Console (never spoken aloud over voice!), while also accepting backup blind-call PIN `7319#` for judges calling without a screen.
4. **Cryptographic SHA-256 Audit Hash Chain & Real Postmortem Webhooks**: Every SQLite change-control entry chains `SHA-256(prev_hash + payload)` verifiable live via `GET /api/audit/verify` (or the **Verify SHA-256** console button). Resolving an incident drops the recessed OLED oscilloscope from **69.8% → 0.2%**, exports a **Markdown Postmortem (`/api/postmortem/latest.md`)**, and optionally dispatches a **real HTTP POST** to your Slack, Discord, or Webhook.site URL!

---

## Quick Start

```bash
# 1. Create virtualenv & install dependencies (Python 3.11+)
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2. Configure environment
cp .env.example .env
# Add GEMINI_API_KEY (and optional Twilio credentials)

# 3. Run RelayOps
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open **http://localhost:8000** to launch the **RelayOps Voice Incident Dispatch Console** & built-in Browser ConversationRelay Simulator (uses the exact same `/ws/relay` protocol, including `play`, `language`, `dtmf`, `interrupt`, and `end` frames).

## Automated Tests

```bash
pytest -v
```

## License

MIT License — see [LICENSE](./LICENSE).

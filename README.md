# RelayOps — Hands-Free Autonomous Voice Incident Commander

**A real-time Twilio ConversationRelay × Google Gemini 3.5 Flash-Lite Voice AI Agent that pages on-call SREs, diagnoses production outages hands-free, enforces 2FA phone-keypad (DTMF) PIN authorization before executing rollbacks, and auto-generates postmortems.**

> *Built for the [Twilio Voice AI Hackathon](https://twilio.devpost.com/) — Track 1: The Voice AI Agent.*
> - **Live Dispatch Console**: https://relayops-voice-commander.onrender.com
> - **Live Twilio Hotline (24/7)**: **`+1 (928) 764-8753`** (`+19287648753`)

![RelayOps Architecture](./docs/architecture.svg)

---

## Why RelayOps?

Getting paged at 3:00 AM while driving, half-asleep, or away from your laptop shouldn't force you to squint at Datadog graphs on a tiny screen while production checkout burns $11,400/minute.

**RelayOps** turns a regular phone call into a **safety-gated SRE Incident Commander** paired with an **Anodized Telecom Dispatch Console** inspired by industrial broadcast turrets and aviation EICAS instrumentation:

1. **Alert-Triggered Outbound Paging (`POST /api/webhooks/alert` & `/api/page-oncall`)**: PagerDuty/Datadog-compatible alert webhooks open a live P0 incident and immediately call the on-call engineer via Twilio Programmable Voice.
2. **Hands-Free Diagnosis with Real Tool Calling**: Ask *"What's blowing up?"* — Google Gemini 3.5 Flash-Lite executes `get_incident_diagnostics` and `query_error_logs` live and reports exact error rates, culprit commit, and root cause in 2 crisp spoken sentences (preserving version numbers like `v4.18.2` and decimals like `68.4%` without robotic TTS splits).
3. **True Barge-In Interruption (`interrupt`)**: Cut off long status readouts mid-sentence (*"Stop—roll back checkout-api to v4.18.1!"*). Async task cancellation + `utteranceUntilInterrupt` context pruning keep turn-taking razor-sharp.
4. **2FA Phone Keypad PIN Gate (`dtmf`)**: Production mutations are **never** executed blindly on voice alone. Gemini calls `arm_rollback_deployment`, locking the change behind a guarded 4-digit on-call PIN (`7319#` demo PIN). The instant the engineer punches `7319#` on their real phone dialpad, RelayOps verifies the PIN, executes the rollback, drops the live recessed OLED oscilloscope from **68.4% → 0.2%**, logs a signed entry to SQLite, and generates a structured **Postmortem Report**.
5. **Global On-Call Multilingual Switching (`language`)**: Press `*` on the keypad (or ask verbally) to switch live TTS & STT mid-call across **English (`en-US`)**, **Traditional Chinese (`zh-TW`)**, and **Japanese (`ja-JP`)** via Twilio ConversationRelay `<Language>` profiles.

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

Open **http://localhost:8000** to launch the **RelayOps Voice Incident Dispatch Console** & built-in Browser ConversationRelay Simulator (uses the exact same `/ws/relay` protocol).

## Automated Tests

```bash
pytest -v
```

## License

MIT License — see [LICENSE](./LICENSE).

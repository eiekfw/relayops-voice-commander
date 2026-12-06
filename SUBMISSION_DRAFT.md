# Devpost Submission Draft — RelayOps (Track 1: The Voice AI Agent)

## Project Title
**RelayOps — Hands-Free Autonomous Voice Incident Commander**

## Short Tagline
*Hands-free Twilio ConversationRelay SRE agent with 2FA DTMF PIN-gated production rollbacks.*

## Track
**Track 1: The Voice AI Agent**

---

## Inspiration
Every software engineer knows the panic of a 3:00 AM P0 page while driving or away from a laptop—fumbling through tiny mobile dashboards while checkout error rates spike past 60%. Standard phone chatbots can only answer FAQs; they can't safely touch production infrastructure. We built **RelayOps** to prove a real phone call can be a **safe, low-latency, enterprise-grade DevOps control plane**.

## What It Does
- **Webhook-to-Phone P0 Paging**: Receives PagerDuty/Datadog-compatible alert webhooks (`POST /api/webhooks/alert`) or one-click War Room triggers (`POST /api/page-oncall`) and immediately dials the on-call engineer via Twilio Programmable Voice.
- **Hands-Free Voice Root-Cause Triage**: Powered by Twilio ConversationRelay + Google Gemini 3.5 Flash-Lite with 8 live SRE Function Calling tools (`get_incident_diagnostics`, `query_error_logs`, `arm_rollback_deployment`, `arm_scale_service`, `arm_regional_failover`, `switch_oncall_language`, `generate_postmortem_report`, `register_oncall_engineer`).
- **True Barge-In Interruption**: Interrupt RelayOps mid-sentence—async task cancellation + `utteranceUntilInterrupt` history pruning stop verbose readouts immediately and respond to your command.
- **2FA Phone Keypad (DTMF) Safety Gate**: Voice AI should never blindly mutate production! When you say *"Roll back checkout-api to v4.18.1"*, RelayOps arms the change and demands your 4-digit on-call PIN via phone keypad (`7319#`). Only after real ConversationRelay `dtmf` verification does RelayOps execute the rollback, drop live error rates from **68.4% → 0.2%**, log a signed audit trail entry in SQLite, and auto-generate an MTTR Postmortem.
- **Live Multilingual On-Call Handoff (`*`)**: Press `*` (or ask by voice) to seamlessly switch live TTS & STT mid-call between **English (`en-US`)**, **Traditional Chinese (`zh-TW`)**, and **Japanese (`ja-JP`)** using Twilio ConversationRelay `language` frames.

## How We Built It
Built from scratch in **Python 3.12 + FastAPI + Uvicorn + SQLite + `google-genai` + `twilio`**, with a live Server-Sent Events (SSE) Enterprise SRE War Room Dashboard featuring animated 4-second error-rate sparklines, 3 selectable P0/P1 production incidents, a signed change-control audit log, live ConversationRelay WebSocket JSON Frame Inspector, and a zero-friction Judge Outbound Pager + Browser Simulator.

## Testing Instructions for Judges
1. **Live Hotline**: Dial **`<INSERT_TWILIO_PHONE_NUMBER>`** (available 24/7 through Feb 16, 2027).
2. **Outbound P0 Page to Your Phone**: Open **`<INSERT_RENDER_URL>`**, enter your phone number in **Judge Outbound Pager**, and click **PAGE MY PHONE NOW**.
3. **Quick Walkthrough**:
   - Ask: *"What's blowing up right now?"*
   - Interrupt mid-sentence: *"Stop—roll back checkout-api to v4.18.1!"*
   - Punch **`7319#`** on your phone keypad to clear the 2FA safety gate → watch the live error rate plunge to **0.2%** and the auto-generated Postmortem appear!
   - Press **`*`** anytime to test live mid-call multilingual switching (`en-US` → `zh-TW` → `ja-JP`).
4. **Public MIT Repo**: **`https://github.com/eiekfw/relayops-voice-commander`**

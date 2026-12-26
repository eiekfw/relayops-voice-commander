# Devpost Submission Draft — RelayOps (Track 1: The Voice AI Agent)

## Project Title
**RelayOps — Voice Incident Commander**

## Short Tagline
*Sub-second Twilio ConversationRelay SRE agent with dynamic 2FA DTMF OTP rollbacks & SHA-256 audit.*

## Track
**Track 1: The Voice AI Agent**

## Demo Video (Public YouTube)
https://youtu.be/swq1oVCKgkA *(to be updated after v2.0 re-recording)*

---

## Inspiration
Every software engineer knows the panic of a 3:00 AM P0 page while driving or away from a laptop—fumbling through tiny mobile dashboards while checkout error rates spike past 60%. Standard phone chatbots can only answer FAQs; they cannot safely touch production infrastructure. We built **RelayOps** to prove a real phone call can be a **sub-second, cryptographically audited, enterprise-grade DevOps control plane**.

## What It Does
- **Webhook-to-Phone P0 Paging**: Receives PagerDuty/Datadog-compatible alert webhooks (`POST /api/webhooks/alert`) or one-click Dispatch Console triggers (`POST /api/page-oncall`) and immediately dials the on-call engineer via Twilio Programmable Voice.
- **Sub-Second Streaming Voice Triage & 10 Live SRE Tools**: Powered by Twilio ConversationRelay (with Deepgram SRE domain `hints` so technical terms like `checkout-api`, `root cause`, and `v4.18.1` transcribe cleanly) + Google Gemini 3.5 Flash-Lite true sentence streaming across **10 live tools**—including **`probe_live_endpoint`** (performs a real SSRF-safe HTTP/HTTPS health check on any public URL such as `github.com` and reads back live HTTP status & latency ms!) and **`end_incident_call`** (graceful Twilio `end` hangup).
- **True Barge-In Interruption + Hardware `play` Audio Cues**: Interrupt RelayOps mid-sentence—async task cancellation + `utteranceUntilInterrupt` context pruning respond immediately. Original pure-Python synthesized 8 kHz PCM WAV cues (`armed.wav`, `approved.wav`, `denied.wav`, `lang.wav`, `probe.wav`) play directly over PSTN via ConversationRelay `play` frames for crisp aviation-style acoustic confirmation.
- **Dynamic Out-of-Band 2FA DTMF OTP Safety Gate**: Voice AI must never blindly mutate production. Arming a rollback generates a fresh random **4-digit OTP challenge code** on the Dispatch Console (never spoken aloud over voice!), while keeping backup PIN **`7319#`** active for judges calling blind without a screen. Only after real ConversationRelay `dtmf` verification does RelayOps execute the rollback, plunge the live OLED oscilloscope from **69.8% → 0.2%**, log a chained **SHA-256** audit entry, auto-generate an exportable **Markdown / Slack Postmortem**, and optionally fire a **real outbound webhook** to Slack, Discord, or Webhook.site!
- **Live Multilingual On-Call Handoff (`*`)**: Press `*` (or ask by voice) to seamlessly switch live TTS & STT mid-call across **English (`en-US`)**, **Traditional Chinese (`zh-TW`)**, and **Japanese (`ja-JP`)** using ConversationRelay `language` frames.

## How We Built It
Built from scratch in **Python 3.12 + FastAPI + Uvicorn + SQLite + `google-genai` + `twilio` + `httpx`**, with zero external media files (all 5 PSTN WAV cues are synthesized procedurally in `app/audio_cues.py`). Security includes **`X-Twilio-Signature` HMAC validation** on `POST /twiml`, SSRF private-IP blocking on live probes & webhooks, and a tamper-evident **SHA-256 hash chain** in SQLite (`GET /api/audit/verify`). The companion **Anodized Telecom Dispatch Console** (Braun / aviation EICAS design, `IBM Plex Sans` & `IBM Plex Mono`) streams live SSE telemetry, a recessed 4-second error-rate oscilloscope, a live TTFT pipeline strip, a tactile 12-key DTMF switchboard, and a raw ConversationRelay JSON Frame Inspector.

## Testing Instructions for Judges (Live 24/7 through Feb 16, 2027)
1. **Live Twilio Hotline**: Dial **`+1 (928) 764-8753`** (`+19287648753`).
2. **Outbound P0 Page to Your Phone**: Open **https://relayops-voice-commander.onrender.com**, optionally paste your own Slack/Discord/Webhook.site URL into the Postmortem Webhook field, enter your E.164 phone number in **Outbound P0 Pager**, and click **Page My Phone Now**.
3. **60-Second Walkthrough**:
   - Ask: *"Hold on—give me the root cause in one line!"* (interrupting RelayOps mid-sentence!)
   - Try a real live external check: *"Probe github.com"* → RelayOps runs a real HTTP GET and reports live status & latency!
   - Say: *"Roll back checkout-api to v4.18.1."* → Hear the `armed.wav` cue and see the random 4-digit **Dynamic OTP** appear in the amber 2FA Change Gate!
   - Punch that **4-digit console OTP** (or blind-call fallback **`7319#`**) on your phone keypad → hear `approved.wav`, watch the OLED oscilloscope plunge **69.8% → 0.2%**, click **Verify SHA-256**, and export the Postmortem!
   - Press **`*`** anytime for live multilingual switching (`en-US` → `zh-TW` → `ja-JP`), or say *"All clear, hang up"* to test ConversationRelay `end`!
4. **Public MIT Repo**: **`https://github.com/eiekfw/relayops-voice-commander`**

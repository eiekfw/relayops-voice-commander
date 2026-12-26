# RelayOps v2 — YouTube Demo Video Script (< 2:20)

> Split-screen (or 1080p Console + Phone PiP): **Left = Real Smartphone on Speakerphone + Keypad**, **Right = Live RelayOps Anodized Telecom Dispatch Console (Recessed OLED Oscilloscope + Live TTFT Pipeline + Dynamic 2FA OTP Gate + SHA-256 Audit + ConversationRelay Frames)**.

### [0:00 – 0:15] COLD OPEN — LIVE P0 OUTBOUND PAGE + SUB-SECOND BARGE-IN!
- Click **Page My Phone Now** (or answer ringing phone from **`+1 (928) 764-8753`**!).
- **RelayOps (Live Twilio ConversationRelay Audio)**:
  > *"Priority zero page from RelayOps! INC-4092: Checkout Payment Gateway 502 Spike on checkout-api..."*
- **You (Barge-In Interrupt mid-sentence!)**:
  > *"Hold on — give me the root cause in one line!"*
- **RelayOps (< 1s streaming Gemini 3.5 Flash-Lite response!)**:
  > *"Deploy v4.18.2 raised Redis retry timeout to 30 seconds, exhausting the pool. Want me to arm a rollback to v4.18.1?"*

### [0:15 – 0:30] REAL LIVE EXTERNAL ENDPOINT PROBE (`probe_live_endpoint`)
- **You**: *"Quick sanity check — probe github.com and then arm a rollback to v4.18.1."*
- **Visual**: `OUTBOUND · play (probe.wav)` + `TOOL · probe_live_endpoint` fires a REAL HTTP GET to `https://github.com` and logs real status + ms latency in Production Stream!
- **Visual**: `OUTBOUND · play (armed.wav)` plays crisp dual caution tones + amber hazard-striped **`2FA Change Gate Armed`** flashes a **fresh random 4-digit Dynamic OTP** (e.g. `OTP: 4821#`, never spoken aloud!).

### [0:30 – 1:05] DYNAMIC 2FA DTMF OTP ROLLBACK + SHA-256 AUDIT + POSTMORTEM
- **Visual**: Punch the **4-digit Dynamic OTP** shown on the Dispatch Console on your real smartphone keypad!
  - Audible `approved.wav` confirmation chime plays right over PSTN!
  - Recessed OLED oscilloscope **plunges vertically 69.8% RED → 0.2% GREEN (`NOMINAL`)**!
  - Click **Verify SHA-256** → flashes **`SHA-256 VERIFIED`** proving tamper-evident audit chain integrity + **Auto-Generated Postmortem** appears with `Export .md` / `Copy Slack` (and real Slack/Webhook.site dispatch if configured)!

### [1:05 – 1:25] LIVE MULTILINGUAL HANDOFF (`*` KEY) + GRACEFUL `end` HANGUP
- Press **`*`** on the phone keypad → hear `lang.wav` chirp → `LANG: EN-US` flips to **`LANG: ZH-TW`** and RelayOps speaks natural Traditional Chinese!
- Say *"謝謝，沒問題了，掛斷吧"* (or *"All clear, hang up"*) → RelayOps says a brief sign-off and emits ConversationRelay `{ "type": "end" }` to gracefully disconnect!

### [1:25 – 2:10] ARCHITECTURE WALKTHROUGH & JUDGE CTA
- Show updated v2.0 `architecture.svg` (10 SRE Tools, Twilio `play`/`hints`/`end`/`X-Twilio-Signature`, Dynamic 2FA OTP, SHA-256 Hash Chain, Real Outbound Webhooks).
- Closing CTA Card: **`+1 (928) 764-8753`** · **`https://relayops-voice-commander.onrender.com`** · **`github.com/eiekfw/relayops-voice-commander`**.

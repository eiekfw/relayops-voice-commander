# RelayOps — YouTube Demo Video Script (< 2:30)

> Split-screen: **Left = Real Smartphone on Speakerphone + Keypad**, **Right = Live RelayOps SRE War Room Dashboard (Error Rate Chart + PIN Gate + ConversationRelay Frames)**.

### [0:00 – 0:15] COLD OPEN — LIVE P0 OUTBOUND PAGE!
- Click **PAGE MY PHONE NOW** (or answer ringing phone already in frame at 0:01!).
- **RelayOps (Live Twilio ConversationRelay Audio)**:
  > *"Priority zero page from RelayOps! INC-4092: Checkout Payment Gateway 502 Spike on checkout-api. Error rate is 68.4 percent since deploy v4.18.2..."*
- **You (Barge-In Interrupt mid-sentence!)**:
  > *"Hold on—give me the root cause in one line!"*
- **RelayOps (instant barge-in adaptation)**:
  > *"Deploy v4.18.2 raised Redis retry timeout to 30 seconds, exhausting the pool and burning eleven thousand dollars a minute. Want me to arm a rollback to v4.18.1?"*

### [0:15 – 0:55] 2FA DTMF PIN-GATED PRODUCTION ROLLBACK
- **You**: *"Yes, roll back checkout-api to v4.18.1 right now."*
- **Visual**: Right HUD flashes amber **`🔐 2FA CHANGE GATE ARMED: Rollback checkout-api v4.18.2 → v4.18.1 — DEMO PIN: 7319#`**.
- **RelayOps**: *"Rollback armed. Punch your 4-digit on-call PIN followed by pound on your keypad to authorize."*
- **Visual**: Close-up of your thumb punching **`7 - 3 - 1 - 9 - #`** on the real smartphone!
  - `INBOUND dtmf` frames fire in the ConversationRelay Inspector.
  - Live SVG error-rate chart **plunges vertically from 68.4% RED → 0.2% GREEN**!
  - Audit log records `[APPROVED] EXECUTE_ROLLBACK` + **Auto-Generated Postmortem** pops in with MTTR!

### [0:55 – 1:25] LIVE MULTILINGUAL ON-CALL HANDOFF (`*` KEY)
- **Visual**: Press **`*`** on the phone keypad → `OUTBOUND language` (`zh-TW`) fires in the Frame Inspector!
- **RelayOps (now speaking natural Traditional Chinese!)**: *"已切換至繁體中文。目前事故 INC-4092 已解除，錯誤率 0.2%。"*
- **Narrator VO**: *"Global on-call handoffs work live mid-call across English, Traditional Chinese, and Japanese using Twilio ConversationRelay `<Language>` switching."*

### [1:25 – 2:05] ARCHITECTURE & ENTERPRISE SAFETY DESIGN
- Show `docs/architecture.svg` + `TWIML & JUDGE GUIDE` modal with live `<ConversationRelay>` XML.
- Explain Python FastAPI WebSocket engine, Gemini 3.5 Flash-Lite 8 SRE tools, PagerDuty/Datadog webhook (`POST /api/webhooks/alert`), and why 2FA DTMF PIN gating solves real enterprise trust barriers for voice AI agents.

### [2:05 – 2:25] JUDGE CALL TO ACTION
- Show live Twilio hotline + Render War Room URL + MIT GitHub repo. *"Page your own phone from the War Room, interrupt RelayOps, and punch 7319# to save production hands-free!"*

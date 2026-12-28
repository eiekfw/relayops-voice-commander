import json
from fastapi.testclient import TestClient

from app.gemini_agent import _extract_complete_sentences, _split_sentences
from app.incident_engine import engine
from app.live_integrations import probe_live_endpoint_sync
from app.main import app


def test_split_and_stream_sentences_preserve_versions_and_decimals():
    chunks = _split_sentences("Deploy v4.18.2 spiked errors to 68.4%! Roll back to v4.18.1?")
    assert chunks == ["Deploy v4.18.2 spiked errors to 68.4%!", "Roll back to v4.18.1?"]
    zh_chunks = _split_sentences("已切換至繁體中文。目前錯誤率 0.2%。")
    assert zh_chunks == ["已切換至繁體中文。", "目前錯誤率 0.2%。"]

    ready, rem = _extract_complete_sentences("Deploy v4.18.2 spiked to 68.4%. Roll back to v4.18")
    assert ready == ["Deploy v4.18.2 spiked to 68.4%."]
    assert "v4.18" in rem


def test_health_head_twiml_hints_and_audio_cues():
    with TestClient(app) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"
        assert r.json()["auditChainValid"] is True

        h = client.head("/health")
        assert h.status_code == 200

        tw = client.post("/twiml", data={"From": "+14155550199", "CallSid": "CA-OPS-1"})
        assert tw.status_code == 200
        xml = tw.text
        assert "<ConversationRelay" in xml
        assert "<Hangup />" in xml
        assert 'preemptible="false"' in xml
        assert 'dtmfDetection="true"' in xml
        assert 'hints="' in xml
        assert "checkout-api" in xml
        assert 'code="en-US"' in xml
        assert 'code="zh-TW"' in xml
        assert 'code="ja-JP"' in xml

        for cue in ["armed.wav", "approved.wav", "denied.wav", "lang.wav", "probe.wav", "disconnect.wav"]:
            au = client.get(f"/api/audio/{cue}")
            assert au.status_code == 200
            assert au.headers["content-type"].startswith("audio/wav")
            assert au.content[:4] == b"RIFF"
            hau = client.head(f"/api/audio/{cue}")
            assert hau.status_code == 200


def test_dynamic_otp_2fa_pin_gate_and_postmortem_export():
    engine.trigger_scenario("checkout_502", actor="pytest")
    assert engine.state["status"] == "ACTIVE"
    assert engine.state["errorRatePct"] > 50.0

    # Arm rollback -> generates dynamic 4-digit OTP challenge (never leaked in message!)
    armed = engine.arm_production_action("rollback")
    assert armed["requiresPin"] is True
    otp = engine.state["pendingAction"]["challengePin"]
    assert len(otp) == 4 and otp.isdigit()
    assert otp not in armed["message"]
    assert engine.state["status"] == "ACTIVE"

    # Wrong PIN denied
    bad = engine.verify_pin_and_execute("0000", via="dtmf")
    assert bad["ok"] is False
    assert engine.state["status"] == "ACTIVE"

    # Dynamic OTP executes rollback and resolves incident
    ok = engine.verify_pin_and_execute(otp, via="dtmf")
    assert ok["ok"] is True
    assert ok["authMode"] == "DYNAMIC_OTP"
    assert engine.state["status"] == "RESOLVED"
    assert engine.state["errorRatePct"] < 1.0
    assert engine.state["currentVersion"] == "v4.18.1"
    assert engine.state["postmortem"] is not None

    # Trailing '#' after auto-verified 4-digit PIN is cleanly ignored (no false denial)
    trailing = engine.process_dtmf("#")
    assert trailing["action"] == "IGNORED"

    # Verify Postmortem Markdown export & SHA-256 audit chain
    with TestClient(app) as client:
        md = client.get("/api/postmortem/latest.md")
        assert md.status_code == 200
        assert "INC-4092" in md.text
        assert "SHA-256 Audit Chain" in md.text

        vc = client.get("/api/audit/verify")
        assert vc.status_code == 200
        assert vc.json()["valid"] is True
        assert vc.json()["checkedEntries"] >= 3


def test_ssrf_protection_on_live_probe():
    for blocked in ["http://127.0.0.1:8000", "http://localhost/admin", "http://169.254.169.254/latest/meta-data/"]:
        res = probe_live_endpoint_sync(blocked)
        assert res["ok"] is False


def test_webhook_alert_and_websocket_e2e_with_play_and_end():
    with TestClient(app) as client:
        wh = client.post("/api/webhooks/alert", json={"scenario": "checkout_502"})
        assert wh.status_code == 200
        assert wh.json()["state"]["incidentId"] == "INC-4092"

        with client.websocket_connect("/ws/relay") as ws:
            ws.send_text(
                json.dumps(
                    {
                        "type": "setup",
                        "sessionId": "VX-TEST",
                        "callSid": "CA-WS-OPS",
                        "from": "pytest-sre",
                        "customParameters": {
                            "callerId": "pytest-sre",
                            "source": "browser-simulator",
                            "publicHttpBase": "https://relayops-voice-commander.onrender.com",
                        },
                    }
                )
            )
            # Send voice prompt asking to arm rollback
            ws.send_text(
                json.dumps(
                    {
                        "type": "prompt",
                        "voicePrompt": "What is blowing up? Roll back checkout-api to v4.18.1!",
                        "lang": "en-US",
                        "last": True,
                    }
                )
            )
            received = []
            for _ in range(16):
                msg = json.loads(ws.receive_text())
                received.append(msg)
                if msg.get("type") == "text" and msg.get("last") is True:
                    break
            assert any(m.get("type") == "text" and m.get("token") for m in received)

            # Test barge-in interrupt
            ws.send_text(json.dumps({"type": "interrupt", "utteranceUntilInterrupt": "Rollback of checkout-api"}))

            # Test * multilingual switch -> emits non-preemptible play cue (lang.wav) + language frame + zh-TW confirmation
            ws.send_text(json.dumps({"type": "dtmf", "digit": "*"}))
            frames_star = [json.loads(ws.receive_text()) for _ in range(3)]
            play_star = [f for f in frames_star if f["type"] == "play" and "lang.wav" in f["source"]]
            assert play_star and play_star[0]["preemptible"] is False
            assert any(f["type"] == "language" and f["ttsLanguage"] == "zh-TW" for f in frames_star)
            assert any(f["type"] == "text" for f in frames_star)

            # Punch dynamic OTP (or fallback 7319) -> emits non-preemptible play cue (approved.wav) + text confirmation
            code = (engine.state.get("pendingAction") or {}).get("challengePin") or "7319"
            for d in list(code):
                ws.send_text(json.dumps({"type": "dtmf", "digit": d}))
            frames_pin = [json.loads(ws.receive_text()) for _ in range(2)]
            play_pin = [f for f in frames_pin if f["type"] == "play" and "approved.wav" in f["source"]]
            assert play_pin and play_pin[0]["preemptible"] is False
            assert any(f["type"] == "text" for f in frames_pin)
            assert engine.state["status"] == "RESOLVED"

            # Say Traditional Chinese hangup -> emits disconnect.wav + end frame automatically!
            ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "謝謝，都正常了，掛斷吧", "lang": "zh-TW", "last": True}))
            end_frames = []
            for _ in range(12):
                msg = json.loads(ws.receive_text())
                end_frames.append(msg)
                if msg.get("type") == "end":
                    break
            assert any(f["type"] == "play" and "disconnect.wav" in f["source"] for f in end_frames)
            assert any(f["type"] == "end" and "handoffData" in f for f in end_frames)

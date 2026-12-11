import json
from fastapi.testclient import TestClient

from app.gemini_agent import _split_sentences
from app.incident_engine import engine
from app.main import app


def test_split_sentences_preserves_versions_and_decimals():
    chunks = _split_sentences("Deploy v4.18.2 spiked errors to 68.4%! Roll back to v4.18.1?")
    assert chunks == ["Deploy v4.18.2 spiked errors to 68.4%!", "Roll back to v4.18.1?"]
    zh_chunks = _split_sentences("已切換至繁體中文。目前錯誤率 0.2%。")
    assert zh_chunks == ["已切換至繁體中文。", "目前錯誤率 0.2%。"]


def test_health_and_twiml_multilingual():
    with TestClient(app) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        tw = client.post("/twiml", data={"From": "+14155550199", "CallSid": "CA-OPS-1"})
        assert tw.status_code == 200
        xml = tw.text
        assert "<ConversationRelay" in xml
        assert 'dtmfDetection="true"' in xml
        assert 'code="en-US"' in xml
        assert 'code="zh-TW"' in xml
        assert 'code="ja-JP"' in xml


def test_pin_gated_rollback_and_postmortem():
    engine.trigger_scenario("checkout_502", actor="pytest")
    assert engine.state["status"] == "ACTIVE"
    assert engine.state["errorRatePct"] > 50.0

    # Arm rollback first
    armed = engine.arm_production_action("rollback")
    assert armed["requiresPin"] is True
    assert engine.state["status"] == "ACTIVE"  # Must NOT mutate prod before PIN!

    # Wrong PIN denied
    bad = engine.verify_pin_and_execute("0000", via="dtmf")
    assert bad["ok"] is False
    assert engine.state["status"] == "ACTIVE"

    # Valid PIN 7319 executes rollback and resolves incident
    ok = engine.verify_pin_and_execute("7319", via="dtmf")
    assert ok["ok"] is True
    assert engine.state["status"] == "RESOLVED"
    assert engine.state["errorRatePct"] < 1.0
    assert engine.state["currentVersion"] == "v4.18.1"
    assert engine.state["postmortem"] is not None

    # Trailing '#' after auto-verified 4-digit PIN is cleanly ignored (no false denial)
    trailing = engine.process_dtmf("#")
    assert trailing["action"] == "IGNORED"


def test_webhook_alert_and_websocket_e2e():
    with TestClient(app) as client:
        # Trigger via external webhook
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
                        "customParameters": {"callerId": "pytest-sre", "source": "browser-simulator"},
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
            for _ in range(12):
                msg = json.loads(ws.receive_text())
                received.append(msg)
                if msg.get("type") == "text" and msg.get("last") is True:
                    break
            assert any(m.get("type") == "text" and m.get("token") for m in received)

            # Test barge-in interrupt
            ws.send_text(json.dumps({"type": "interrupt", "utteranceUntilInterrupt": "Rollback of checkout-api"}))

            # Test * multilingual switch to zh-TW
            ws.send_text(json.dumps({"type": "dtmf", "digit": "*"}))
            lang_msg = json.loads(ws.receive_text())
            assert lang_msg["type"] == "language"
            assert lang_msg["ttsLanguage"] == "zh-TW"
            spoken_zh = json.loads(ws.receive_text())
            assert spoken_zh["type"] == "text"

            # Punch PIN 7-3-1-9 to authorize rollback
            for d in ["7", "3", "1", "9"]:
                ws.send_text(json.dumps({"type": "dtmf", "digit": d}))
            pin_reply = json.loads(ws.receive_text())
            assert pin_reply["type"] == "text"
            assert engine.state["status"] == "RESOLVED"

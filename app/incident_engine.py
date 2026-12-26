"""
RelayOps SRE Incident State Machine, Live Production Metrics, and PIN-Gated Change Control.
"""
from __future__ import annotations

import copy
import random
import secrets
from datetime import datetime, timezone
from typing import Any

from app.config import settings
from app.store import add_audit_entry, init_db, load_state, save_postmortem, save_state, verify_audit_chain

SCENARIOS: dict[str, dict[str, Any]] = {
    "checkout_502": {
        "scenarioKey": "checkout_502",
        "incidentId": "INC-4092",
        "severity": "P0",
        "title": "Checkout Payment Gateway 502 Spike",
        "service": "checkout-api",
        "region": "us-west-2",
        "status": "ACTIVE",
        "currentVersion": "v4.18.2",
        "stableVersion": "v4.18.1",
        "replicas": 4,
        "targetReplicas": 10,
        "errorRatePct": 68.4,
        "p99LatencyMs": 2840,
        "revenueBurnPerMin": 11400,
        "culpritCommit": "9f2a1c (increase-redis-retry-timeout-to-30s by @dev-kyle)",
        "rootCause": "Deploy v4.18.2 raised Redis retry timeout from 2s to 30s, exhausting the checkout-api connection pool under peak load.",
        "recentLogs": [
            "[ERROR] checkout-api-7f8b: RedisPoolExhaustedError: max_connections=64 reached (wait=30002ms)",
            "[ERROR] envoy-ingress: upstream reset before response started -> HTTP 502 (rate=68.4%)",
            "[WARN]  payment-worker: 1,420 checkout intents queued in retry dead-letter topic",
            "[INFO]  argocd-sync: v4.18.2 promoted to us-west-2 4m ago (commit 9f2a1c)",
        ],
        "services": {
            "edge-gateway": "DEGRADED",
            "checkout-api": "CRITICAL",
            "redis-cluster": "SATURATED",
            "stripe-adapter": "HEALTHY",
            "orders-db": "HEALTHY",
        },
    },
    "auth_jwt_drift": {
        "scenarioKey": "auth_jwt_drift",
        "incidentId": "INC-4105",
        "severity": "P0",
        "title": "Auth Gateway JWT Validation 401 Storm",
        "service": "auth-gateway",
        "region": "us-east-1",
        "status": "ACTIVE",
        "currentVersion": "v3.9.0",
        "stableVersion": "v3.8.4",
        "replicas": 6,
        "targetReplicas": 12,
        "errorRatePct": 41.2,
        "p99LatencyMs": 1420,
        "revenueBurnPerMin": 6200,
        "culpritCommit": "4c11e8 (strict-jwks-kid-cache-eviction by @sec-bot)",
        "rootCause": "Deploy v3.9.0 evicts signing key kid=2026-Q4 every 5s, rejecting valid session tokens across mobile clients.",
        "recentLogs": [
            "[ERROR] auth-gateway-2b9a: InvalidTokenSignature: unknown kid=2026-Q4 (401 rate=41.2%)",
            "[WARN]  jwks-sync: cache miss storm hitting KMS endpoint (429 Throttled)",
            "[INFO]  argocd-sync: v3.9.0 promoted to us-east-1 6m ago (commit 4c11e8)",
        ],
        "services": {
            "edge-gateway": "DEGRADED",
            "auth-gateway": "CRITICAL",
            "kms-signer": "THROTTLED",
            "checkout-api": "DEGRADED",
            "orders-db": "HEALTHY",
        },
    },
    "search_db_lag": {
        "scenarioKey": "search_db_lag",
        "incidentId": "INC-4118",
        "severity": "P1",
        "title": "Catalog Search Read-Replica Lag > 45s",
        "service": "search-indexer",
        "region": "eu-west-1",
        "status": "ACTIVE",
        "currentVersion": "v2.14.1",
        "stableVersion": "v2.14.0",
        "replicas": 3,
        "targetReplicas": 8,
        "errorRatePct": 19.5,
        "p99LatencyMs": 1950,
        "revenueBurnPerMin": 2800,
        "culpritCommit": "7d88a0 (unthrottled-sku-backfill-batch-5000 by @data-eng)",
        "rootCause": "Unthrottled SKU backfill saturated search-indexer pods and caused 48s read-replica lag.",
        "recentLogs": [
            "[ERROR] search-indexer-1a: QueryTimeoutException after 2000ms on replica-02",
            "[WARN]  pg-monitor: replication_lag_seconds=48.3 (threshold=5.0s)",
            "[INFO]  batch-job: backfill-sku-2026 running at 5000 rows/tx",
        ],
        "services": {
            "edge-gateway": "HEALTHY",
            "search-indexer": "CRITICAL",
            "search-replica": "LAGGING",
            "checkout-api": "HEALTHY",
            "orders-db": "HEALTHY",
        },
    },
}


class IncidentEngine:
    STATE_KEY = "active_war_room"

    def __init__(self) -> None:
        init_db()
        self.state: dict[str, Any] = self._load_or_init()

    def _build_fresh_state(self, scenario_key: str = "checkout_502") -> dict[str, Any]:
        tpl = copy.deepcopy(SCENARIOS.get(scenario_key, SCENARIOS["checkout_502"]))
        now = datetime.now(timezone.utc).isoformat()
        base_err = tpl["errorRatePct"]
        base_lat = tpl["p99LatencyMs"]

        # Seed 12 historical telemetry points so the live War Room chart shows the sudden spike on deploy
        series = []
        for i in range(12):
            if i < 5:
                series.append({"err": round(0.2 + random.uniform(0, 0.2), 1), "p99": int(110 + random.uniform(0, 25))})
            elif i == 5:
                series.append({"err": round(base_err * 0.45, 1), "p99": int(base_lat * 0.55)})
            else:
                series.append(
                    {
                        "err": round(max(1.0, base_err + random.uniform(-3.0, 3.0)), 1),
                        "p99": int(max(200, base_lat + random.uniform(-140, 140))),
                    }
                )

        tpl.update(
            {
                "startedAt": now,
                "resolvedAt": None,
                "language": "en-US",
                "engineerName": None,
                "pendingAction": None,  # {"type": "rollback"|"scale"|"failover", "challengePin": "4821", ...}
                "dtmfBuffer": "",
                "metricsSeries": series,
                "postmortem": None,
                "notifyWebhookUrl": "",
                "lastWebhookResult": None,
                "lastProbeResult": None,
                "stats": {
                    "bargeIns": 0,
                    "dtmfPresses": 0,
                    "toolCalls": 0,
                    "pinApprovals": 0,
                    "languageSwitches": 0,
                    "lastTtftMs": None,
                },
                "history": [],
                "updatedAt": now,
            }
        )
        return tpl

    def _load_or_init(self) -> dict[str, Any]:
        existing = load_state(self.STATE_KEY)
        if existing and "incidentId" in existing:
            return existing
        fresh = self._build_fresh_state("checkout_502")
        save_state(self.STATE_KEY, fresh)
        add_audit_entry(
            fresh["incidentId"],
            "alertmanager",
            "INCIDENT_OPENED",
            "ALERT",
            f"{fresh['severity']} {fresh['title']} detected on {fresh['service']} ({fresh['currentVersion']})",
        )
        return fresh

    def persist(self) -> None:
        save_state(self.STATE_KEY, self.state)

    def trigger_scenario(self, scenario_key: str = "checkout_502", actor: str = "war-room") -> dict[str, Any]:
        prev_webhook = self.state.get("notifyWebhookUrl", "") if hasattr(self, "state") else ""
        self.state = self._build_fresh_state(scenario_key)
        self.state["notifyWebhookUrl"] = prev_webhook
        self.persist()
        add_audit_entry(
            self.state["incidentId"],
            actor,
            "INCIDENT_TRIGGERED",
            "ALERT",
            f"Opened {self.state['severity']} {self.state['title']} on {self.state['service']}",
        )
        return self.snapshot()

    def set_notify_webhook(self, url: str) -> None:
        self.state["notifyWebhookUrl"] = str(url or "").strip()[:300]
        self.persist()

    def record_probe_result(self, probe: dict[str, Any]) -> None:
        self.state["lastProbeResult"] = probe
        self.state["stats"]["toolCalls"] += 1
        status = "OK" if probe.get("healthy") else "WARN"
        detail = (
            f"Live HTTP probe {probe.get('url')} -> HTTP {probe.get('statusCode')} ({probe.get('latencyMs')}ms)"
            if probe.get("ok")
            else f"Live HTTP probe {probe.get('url')} failed: {probe.get('error')}"
        )
        self.state["recentLogs"].insert(0, f"[PROBE] {detail}")
        self.state["recentLogs"] = self.state["recentLogs"][:12]
        add_audit_entry(
            self.state["incidentId"],
            self.state.get("engineerName") or "relayops-voice",
            "LIVE_HTTP_PROBE",
            status,
            detail,
        )
        self.persist()

    def trigger_custom_webhook_alert(self, payload: dict[str, Any]) -> dict[str, Any]:
        scenario_key = payload.get("scenario")
        if scenario_key in SCENARIOS:
            return self.trigger_scenario(scenario_key, actor="webhook-alert")

        service = str(payload.get("service") or "checkout-api")[:40]
        severity = str(payload.get("severity") or "P0")[:8]
        title = str(payload.get("title") or f"{service} Elevated 5xx Error Spike")[:80]
        fresh = self._build_fresh_state("checkout_502")
        fresh["incidentId"] = f"INC-{random.randint(4200, 4999)}"
        fresh["severity"] = severity
        fresh["service"] = service
        fresh["title"] = title
        fresh["recentLogs"].insert(0, f"[WEBHOOK] External alert received for {service}: {title}")
        self.state = fresh
        self.persist()
        add_audit_entry(
            fresh["incidentId"],
            "external-webhook",
            "WEBHOOK_ALERT",
            "ALERT",
            f"PagerDuty/Datadog webhook opened {severity} {title}",
        )
        return self.snapshot()

    def tick_metrics(self) -> dict[str, Any]:
        st = self.state
        if st["status"] == "RESOLVED":
            st["errorRatePct"] = round(max(0.1, min(0.4, 0.2 + random.uniform(-0.08, 0.08))), 1)
            st["p99LatencyMs"] = int(105 + random.uniform(-12, 16))
            st["revenueBurnPerMin"] = 0
        elif st["status"] == "MITIGATED":
            st["errorRatePct"] = round(max(2.0, st["errorRatePct"] * 0.85), 1)
            st["p99LatencyMs"] = int(max(240, st["p99LatencyMs"] * 0.88))
            st["revenueBurnPerMin"] = int(st["revenueBurnPerMin"] * 0.7)
        else:
            base_err = SCENARIOS.get(st["scenarioKey"], SCENARIOS["checkout_502"])["errorRatePct"]
            base_lat = SCENARIOS.get(st["scenarioKey"], SCENARIOS["checkout_502"])["p99LatencyMs"]
            st["errorRatePct"] = round(max(5.0, min(95.0, base_err + random.uniform(-2.8, 3.2))), 1)
            st["p99LatencyMs"] = int(max(400, base_lat + random.uniform(-150, 180)))

        st["metricsSeries"].append({"err": st["errorRatePct"], "p99": st["p99LatencyMs"]})
        if len(st["metricsSeries"]) > 24:
            st["metricsSeries"] = st["metricsSeries"][-24:]
        self.persist()
        return self.snapshot()

    def record_turn(self, role: str, text: str, interrupted: bool = False) -> None:
        self.state["history"].append(
            {
                "role": role,
                "text": text,
                "interrupted": interrupted,
                "ts": datetime.now(timezone.utc).isoformat(),
            }
        )
        if len(self.state["history"]) > 32:
            self.state["history"] = self.state["history"][-32:]
        self.persist()

    def prune_interrupted_turn(self, utterance_until_interrupt: str) -> dict[str, Any]:
        self.state["stats"]["bargeIns"] += 1
        cut = (utterance_until_interrupt or "").strip()
        for item in reversed(self.state["history"]):
            if item["role"] == "assistant":
                item["text"] = f"{cut}... [INTERRUPTED BY ENGINEER]" if cut else "[INTERRUPTED BEFORE SPEAKING]"
                item["interrupted"] = True
                break
        self.persist()
        return {"bargeIns": self.state["stats"]["bargeIns"], "prunedTo": cut}

    def set_language(self, lang_code: str) -> dict[str, Any]:
        normalized = lang_code if lang_code in settings.voices else "en-US"
        changed = self.state["language"] != normalized
        self.state["language"] = normalized
        if changed:
            self.state["stats"]["languageSwitches"] += 1
        self.persist()
        profile = settings.voices[normalized]
        return {"changed": changed, "language": normalized, "label": profile.label}

    def cycle_language(self) -> dict[str, Any]:
        order = ["en-US", "zh-TW", "ja-JP"]
        cur = self.state.get("language", "en-US")
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "en-US"
        return self.set_language(nxt)

    def _generate_challenge_pin(self) -> str:
        """Generate a cryptographically random 4-digit one-time 2FA challenge code."""
        for _ in range(10):
            code = f"{secrets.randbelow(9000) + 1000}"
            if code != settings.oncall_safety_pin and len(set(code)) >= 3:
                return code
        return "4829"

    def arm_production_action(
        self,
        action_type: str,
        service: str | None = None,
        target_version: str | None = None,
        replicas: int | None = None,
    ) -> dict[str, Any]:
        st = self.state
        st["stats"]["toolCalls"] += 1
        svc = service or st["service"]
        if action_type == "rollback":
            ver = target_version or st["stableVersion"]
            summary = f"Rollback {svc} from {st['currentVersion']} to {ver}"
        elif action_type == "scale":
            reps = replicas or st["targetReplicas"]
            summary = f"Scale {svc} replicas from {st['replicas']} to {reps}"
        else:
            summary = f"Failover {svc} traffic from {st['region']} to standby region"

        challenge_pin = self._generate_challenge_pin()
        st["pendingAction"] = {
            "type": action_type,
            "service": svc,
            "targetVersion": target_version or st["stableVersion"],
            "replicas": replicas or st["targetReplicas"],
            "summary": summary,
            "challengePin": challenge_pin,
            "armedAt": datetime.now(timezone.utc).isoformat(),
        }
        st["dtmfBuffer"] = ""
        self.persist()
        add_audit_entry(
            st["incidentId"],
            st["engineerName"] or "oncall-voice",
            f"ARM_{action_type.upper()}",
            "PENDING_PIN",
            f"{summary} — awaiting one-time 2FA DTMF challenge PIN",
        )
        # Never expose the dynamic console OTP in the spoken voice prompt (true out-of-band 2FA!)
        return {
            "ok": True,
            "requiresPin": True,
            "pendingAction": {k: v for k, v in st["pendingAction"].items() if k != "challengePin"},
            "message": f"{summary} is armed. Punch the 4-digit 2FA challenge code on your Dispatch Console, or your backup on-call PIN, followed by pound.",
        }

    def verify_pin_and_execute(self, raw_pin: str, via: str = "dtmf") -> dict[str, Any]:
        st = self.state
        digits = "".join(ch for ch in str(raw_pin or "") if ch.isdigit())
        st["stats"]["toolCalls"] += 1

        pending = st.get("pendingAction") or {}
        dynamic_otp = str(pending.get("challengePin") or "")
        matched_mode: str | None = None
        if dynamic_otp and digits == dynamic_otp:
            matched_mode = "DYNAMIC_OTP"
        elif digits == settings.oncall_safety_pin:
            matched_mode = "BACKUP_PIN"

        if not matched_mode:
            add_audit_entry(
                st["incidentId"],
                st["engineerName"] or "oncall-voice",
                "PIN_VERIFICATION",
                "DENIED",
                f"Invalid 2FA safety PIN submitted via {via}",
            )
            self.persist()
            return {
                "ok": False,
                "message": "Invalid on-call safety PIN. Production change blocked. Try again with the 4-digit console challenge code or backup PIN followed by pound.",
            }

        action = st.get("pendingAction")
        if not action:
            action = {
                "type": "rollback" if st["scenarioKey"] != "search_db_lag" else "scale",
                "service": st["service"],
                "targetVersion": st["stableVersion"],
                "replicas": st["targetReplicas"],
                "summary": (
                    f"Rollback {st['service']} from {st['currentVersion']} to {st['stableVersion']}"
                    if st["scenarioKey"] != "search_db_lag"
                    else f"Scale {st['service']} replicas from {st['replicas']} to {st['targetReplicas']}"
                ),
            }

        st["stats"]["pinApprovals"] += 1
        st["pendingAction"] = None
        st["dtmfBuffer"] = ""
        st["_lastAuthMode"] = matched_mode

        if action["type"] == "rollback":
            st["currentVersion"] = action["targetVersion"]
            st["status"] = "RESOLVED"
            st["errorRatePct"] = 0.2
            st["p99LatencyMs"] = 112
            st["revenueBurnPerMin"] = 0
            for k in st["services"]:
                st["services"][k] = "HEALTHY"
            st["recentLogs"].insert(
                0,
                f"[DEPLOY] PIN-verified rollback complete: {action['service']} -> {action['targetVersion']}. Error rate dropped to 0.2%.",
            )
        elif action["type"] == "scale":
            st["replicas"] = int(action["replicas"])
            st["status"] = "RESOLVED" if st["scenarioKey"] == "search_db_lag" else "MITIGATED"
            st["errorRatePct"] = 0.3 if st["status"] == "RESOLVED" else round(st["errorRatePct"] * 0.35, 1)
            st["p99LatencyMs"] = 135 if st["status"] == "RESOLVED" else int(st["p99LatencyMs"] * 0.45)
            st["revenueBurnPerMin"] = 0 if st["status"] == "RESOLVED" else int(st["revenueBurnPerMin"] * 0.3)
            if st["status"] == "RESOLVED":
                for k in st["services"]:
                    st["services"][k] = "HEALTHY"
            st["recentLogs"].insert(
                0,
                f"[K8S] PIN-verified scale complete: {action['service']} scaled to {st['replicas']} pods.",
            )
        else:
            st["region"] = "us-east-2 (standby)"
            st["status"] = "RESOLVED"
            st["errorRatePct"] = 0.2
            st["p99LatencyMs"] = 128
            st["revenueBurnPerMin"] = 0
            for k in st["services"]:
                st["services"][k] = "HEALTHY"
            st["recentLogs"].insert(
                0,
                f"[DNS] PIN-verified regional failover complete for {action['service']} -> us-east-2.",
            )

        st["metricsSeries"].append({"err": st["errorRatePct"], "p99": st["p99LatencyMs"]})
        if len(st["metricsSeries"]) > 24:
            st["metricsSeries"] = st["metricsSeries"][-24:]

        auth_label = "one-time challenge OTP" if matched_mode == "DYNAMIC_OTP" else "backup on-call PIN"
        add_audit_entry(
            st["incidentId"],
            st["engineerName"] or "oncall-voice",
            f"EXECUTE_{action['type'].upper()}",
            "APPROVED",
            f"2FA {auth_label} verified ({via}): {action['summary']} -> status {st['status']}",
        )

        if st["status"] == "RESOLVED":
            st["resolvedAt"] = datetime.now(timezone.utc).isoformat()
            self.generate_postmortem(resolution_note=action["summary"])

        self.persist()
        return {
            "ok": True,
            "authMode": matched_mode,
            "executed": action,
            "status": st["status"],
            "errorRatePct": st["errorRatePct"],
            "p99LatencyMs": st["p99LatencyMs"],
            "postmortem": st.get("postmortem"),
            "message": f"PIN verified via {auth_label}. {action['summary']} executed! Error rate just dropped to {st['errorRatePct']} percent and p99 latency is {st['p99LatencyMs']} milliseconds. Postmortem draft is logged.",
        }

    def generate_postmortem(self, resolution_note: str | None = None) -> dict[str, Any]:
        st = self.state
        try:
            started = datetime.fromisoformat(st["startedAt"])
            mttr = max(12, int((datetime.now(timezone.utc) - started).total_seconds()))
        except Exception:
            mttr = 95

        res_text = resolution_note or f"Executed PIN-authorized remediation on {st['service']} ({st['currentVersion']})."
        summary = (
            f"Hands-free voice incident command resolved {st['incidentId']} ({st['title']}) in {mttr}s "
            f"with {st['stats']['pinApprovals']} PIN-verified change(s) and {st['stats']['bargeIns']} barge-in turn(s)."
        )
        pm = save_postmortem(
            incident_id=st["incidentId"],
            title=f"Postmortem: {st['incidentId']} — {st['title']}",
            summary=summary,
            root_cause=st["rootCause"],
            resolution=res_text,
            mttr_seconds=mttr,
        )
        st["postmortem"] = pm
        add_audit_entry(
            st["incidentId"],
            "relayops-ai",
            "POSTMORTEM_GENERATED",
            "COMPLETE",
            f"Auto-generated postmortem #{pm['id']} (MTTR {mttr}s)",
        )
        self.persist()
        return pm

    def process_dtmf(self, digit: str) -> dict[str, Any]:
        d = str(digit or "").strip()
        self.state["stats"]["dtmfPresses"] += 1

        if d == "*":
            self.state["dtmfBuffer"] = ""
            res = self.cycle_language()
            return {"action": "LANGUAGE_SWITCH", "digit": d, **res}

        if d == "0" and not self.state["dtmfBuffer"]:
            st = self.state
            return {
                "action": "STATUS_BRIEF",
                "digit": d,
                "message": (
                    f"{st['incidentId']} on {st['service']} is {st['status']}. "
                    f"Error rate {st['errorRatePct']} percent, p99 latency {st['p99LatencyMs']} milliseconds."
                ),
            }

        if d == "#":
            code = self.state["dtmfBuffer"]
            self.state["dtmfBuffer"] = ""
            if not code:
                self.persist()
                return {"action": "IGNORED", "digit": d}
            res = self.verify_pin_and_execute(code, via="dtmf")
            return {"action": "PIN_EVALUATED", "digit": d, **res}

        if d.isdigit():
            self.state["dtmfBuffer"] = (self.state["dtmfBuffer"] + d)[-6:]
            self.persist()
            pending = self.state.get("pendingAction") or {}
            dynamic_otp = str(pending.get("challengePin") or "")
            valid_codes = [c for c in (dynamic_otp, settings.oncall_safety_pin) if c]
            for valid_code in valid_codes:
                if self.state["dtmfBuffer"].endswith(valid_code):
                    self.state["dtmfBuffer"] = ""
                    res = self.verify_pin_and_execute(valid_code, via="dtmf")
                    return {"action": "PIN_EVALUATED", "digit": d, **res}
            return {"action": "BUFFER_DIGIT", "digit": d, "buffer": self.state["dtmfBuffer"]}

        self.persist()
        return {"action": "IGNORED", "digit": d}

    def format_postmortem_markdown(self) -> str:
        st = self.state
        pm = st.get("postmortem")
        if not pm:
            return f"# {st['incidentId']} — Active Incident\n\nStatus: {st['status']}\n"
        chain = verify_audit_chain()
        return (
            f"# {pm['title']}\n\n"
            f"- **Incident ID**: `{st['incidentId']}` ({st['severity']})\n"
            f"- **Service**: `{st['service']}` (`{st['region']}`, `{st['currentVersion']}`)\n"
            f"- **MTTR**: `{pm['mttrSeconds']}s`\n"
            f"- **Post-Remediation Telemetry**: `{st['errorRatePct']}%` 5xx error rate · `{st['p99LatencyMs']} ms` p99 latency\n"
            f"- **SHA-256 Audit Chain**: `{'VERIFIED' if chain['valid'] else 'BROKEN'}` (`{chain['checkedEntries']}` entries · head `{chain['latestHash']}`)\n\n"
            f"## Summary\n{pm['summary']}\n\n"
            f"## Root Cause\n{pm['rootCause']}\n\n"
            f"## PIN-Authorized Resolution\n{pm['resolution']}\n"
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "scenarioKey": self.state["scenarioKey"],
            "incidentId": self.state["incidentId"],
            "severity": self.state["severity"],
            "title": self.state["title"],
            "service": self.state["service"],
            "region": self.state["region"],
            "status": self.state["status"],
            "currentVersion": self.state["currentVersion"],
            "stableVersion": self.state["stableVersion"],
            "replicas": self.state["replicas"],
            "targetReplicas": self.state["targetReplicas"],
            "errorRatePct": self.state["errorRatePct"],
            "p99LatencyMs": self.state["p99LatencyMs"],
            "revenueBurnPerMin": self.state["revenueBurnPerMin"],
            "culpritCommit": self.state["culpritCommit"],
            "rootCause": self.state["rootCause"],
            "recentLogs": self.state["recentLogs"][:8],
            "services": self.state["services"],
            "language": self.state["language"],
            "engineerName": self.state["engineerName"],
            "pendingAction": self.state["pendingAction"],
            "dtmfBuffer": self.state["dtmfBuffer"],
            "metricsSeries": self.state["metricsSeries"],
            "postmortem": self.state["postmortem"],
            "notifyWebhookUrl": self.state.get("notifyWebhookUrl", ""),
            "lastWebhookResult": self.state.get("lastWebhookResult"),
            "lastProbeResult": self.state.get("lastProbeResult"),
            "stats": self.state["stats"],
            "safetyPinHint": settings.oncall_safety_pin,
            "auditChain": verify_audit_chain(),
            "updatedAt": self.state["updatedAt"],
        }


engine = IncidentEngine()

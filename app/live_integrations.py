"""
Real external SRE integrations (SSRF-protected):
1. Live HTTP/HTTPS endpoint health probing (`probe_live_endpoint` Gemini SRE tool)
2. Real Outbound Postmortem Webhook dispatch (Slack / Discord / Webhook.site compatible)
"""
from __future__ import annotations

import ipaddress
import socket
import time
from typing import Any
from urllib.parse import urlparse

import httpx


def _validate_public_http_url(raw_url: str, require_https: bool = False) -> tuple[str | None, str | None]:
    candidate = str(raw_url or "").strip()
    if not candidate:
        return None, "URL is empty"
    if not candidate.startswith(("http://", "https://")):
        candidate = "https://" + candidate

    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https"):
        return None, "Only HTTP/HTTPS URLs are permitted"
    if require_https and parsed.scheme != "https":
        return None, "Webhook URL must use HTTPS"

    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.endswith(".local"):
        return None, "Local/internal hosts are blocked"

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror:
        return None, f"Could not resolve host '{host}'"

    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
                return None, f"Non-public IP address ({ip_str}) blocked for security"
        except ValueError:
            return None, f"Invalid IP resolution for '{host}'"

    return candidate, None


def probe_live_endpoint_sync(raw_url: str, timeout: float = 4.0) -> dict[str, Any]:
    """Perform a real, SSRF-safe HTTP GET health check and return live status & latency."""
    url, err = _validate_public_http_url(raw_url, require_https=False)
    if err or not url:
        return {"ok": False, "url": raw_url, "error": err or "Invalid URL"}

    started = time.perf_counter()
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": "RelayOps-SRE-Probe/2.0"}) as client:
            resp = client.get(url)
        latency_ms = int((time.perf_counter() - started) * 1000)
        healthy = 200 <= resp.status_code < 400
        return {
            "ok": True,
            "url": url,
            "healthy": healthy,
            "statusCode": resp.status_code,
            "latencyMs": latency_ms,
            "server": resp.headers.get("server", "unknown")[:40],
        }
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        return {
            "ok": False,
            "url": url,
            "healthy": False,
            "latencyMs": latency_ms,
            "error": str(exc)[:140],
        }


async def dispatch_postmortem_webhook(webhook_url: str, incident_state: dict[str, Any], postmortem: dict[str, Any]) -> dict[str, Any]:
    """Dispatch a real Slack / Discord / generic JSON webhook alert upon PIN-verified remediation."""
    url, err = _validate_public_http_url(webhook_url, require_https=True)
    if err or not url:
        return {"ok": False, "error": err or "Invalid webhook URL"}

    summary_line = (
        f"[RelayOps RESOLVED] {incident_state['incidentId']} ({incident_state['title']}) — "
        f"{postmortem['resolution']} | Error Rate: {incident_state['errorRatePct']}% | "
        f"p99: {incident_state['p99LatencyMs']}ms | MTTR: {postmortem['mttrSeconds']}s"
    )
    payload = {
        "text": summary_line,       # Slack / generic incoming webhook
        "content": summary_line,    # Discord incoming webhook
        "relayops": {
            "incidentId": incident_state["incidentId"],
            "service": incident_state["service"],
            "status": incident_state["status"],
            "version": incident_state["currentVersion"],
            "errorRatePct": incident_state["errorRatePct"],
            "p99LatencyMs": incident_state["p99LatencyMs"],
            "postmortem": postmortem,
        },
    }
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(url, json=payload, headers={"User-Agent": "RelayOps-Webhook/2.0"})
        latency_ms = int((time.perf_counter() - started) * 1000)
        return {
            "ok": 200 <= resp.status_code < 300,
            "statusCode": resp.status_code,
            "latencyMs": latency_ms,
            "url": url,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:140], "url": url}

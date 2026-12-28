"""
Google Gemini 3.5 Flash-Lite true streaming voice orchestrator with 10 live SRE tools
(including real HTTP endpoint probing & graceful call termination), minimal-latency
thinking config, Gemini 3.x thought_signature preservation, barge-in cancellation,
and deterministic fallback.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any, Awaitable, Callable

from google import genai
from google.genai import types

from app.config import settings
from app.incident_engine import IncidentEngine
from app.live_integrations import probe_live_endpoint_sync

_client: genai.Client | None = None
_thinking_zero_supported: bool = True


def _get_client() -> genai.Client | None:
    global _client
    if not settings.gemini_api_key:
        return None
    if _client is None:
        _client = genai.Client(api_key=settings.gemini_api_key)
    return _client


SRE_TOOLS = [
    types.Tool(
        function_declarations=[
            types.FunctionDeclaration(
                name="get_incident_diagnostics",
                description="Returns current active incident details: severity, service, error rate, p99 latency, revenue burn, culprit commit, and root cause.",
                parameters=types.Schema(type=types.Type.OBJECT, properties={}),
            ),
            types.FunctionDeclaration(
                name="query_error_logs",
                description="Returns the latest production error log lines for the impacted service.",
                parameters=types.Schema(type=types.Type.OBJECT, properties={}),
            ),
            types.FunctionDeclaration(
                name="arm_rollback_deployment",
                description="Arms a production rollback of the affected service to its last known stable version. Generates a dynamic 4-digit 2FA DTMF challenge PIN on the Dispatch Console and requires phone keypad authorization.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "service": types.Schema(type=types.Type.STRING, description="Service name (optional)"),
                        "target_version": types.Schema(type=types.Type.STRING, description="Target stable version (optional)"),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="arm_scale_service",
                description="Arms horizontal pod autoscaling for the impacted service. Requires 4-digit DTMF 2FA PIN authorization.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "replicas": types.Schema(type=types.Type.INTEGER, description="Desired pod count"),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="arm_regional_failover",
                description="Arms a DNS traffic failover to the standby cloud region. Requires 4-digit DTMF 2FA PIN authorization.",
                parameters=types.Schema(type=types.Type.OBJECT, properties={}),
            ),
            types.FunctionDeclaration(
                name="switch_oncall_language",
                description="Switches the live Twilio ConversationRelay call language between en-US (English), zh-TW (Traditional Chinese), and ja-JP (Japanese).",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "language": types.Schema(
                            type=types.Type.STRING,
                            description="BCP-47 language code: en-US, zh-TW, or ja-JP",
                        )
                    },
                    required=["language"],
                ),
            ),
            types.FunctionDeclaration(
                name="generate_postmortem_report",
                description="Generates and saves a structured SRE postmortem document in SQLite for the current incident.",
                parameters=types.Schema(type=types.Type.OBJECT, properties={}),
            ),
            types.FunctionDeclaration(
                name="register_oncall_engineer",
                description="Records the on-call engineer name in the incident audit trail.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "name": types.Schema(type=types.Type.STRING, description="Engineer name or handle"),
                    },
                    required=["name"],
                ),
            ),
            types.FunctionDeclaration(
                name="probe_live_endpoint",
                description="Performs a REAL live HTTP/HTTPS health check against any public website or API URL (e.g. github.com, google.com, relayops-voice-commander.onrender.com) and returns real HTTP status code and latency in milliseconds.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "url": types.Schema(type=types.Type.STRING, description="Public domain or URL to probe live"),
                    },
                    required=["url"],
                ),
            ),
            types.FunctionDeclaration(
                name="end_incident_call",
                description="Gracefully terminates the live Twilio phone call after speaking a brief farewell when the engineer says hang up, dismiss, all clear, or goodbye.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "reason": types.Schema(type=types.Type.STRING, description="Brief reason for ending the call"),
                    },
                ),
            ),
        ]
    )
]


def _sanitize_voice(text: str) -> str:
    cleaned = re.sub(r"\*[^*]+\*", "", text or "")
    cleaned = re.sub(r"[`#_>]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _split_sentences(text: str) -> list[str]:
    clean = _sanitize_voice(text)
    if not clean:
        return []
    parts = re.split(r"(?<=[。！？])|(?<=[.!?])(?=\s|$)", clean)
    return [p.strip() for p in parts if p.strip()]


def _extract_complete_sentences(buf: str) -> tuple[list[str], str]:
    """
    Split complete sentences out of a streaming text buffer while keeping any
    incomplete trailing fragment (and never splitting inside v4.18.2 or 68.4%).
    """
    pattern = re.compile(r"(?<=[。！？])|(?<=[.!?])(?=\s)")
    parts = pattern.split(buf)
    if len(parts) <= 1:
        return [], buf
    complete = [_sanitize_voice(p) for p in parts[:-1]]
    complete = [c for c in complete if c]
    return complete, parts[-1]


def _build_system_instruction(eng: IncidentEngine) -> str:
    st = eng.state
    lang = st.get("language", "en-US")
    lang_directive = {
        "zh-TW": "Respond naturally in concise Traditional Chinese (Taiwan SRE terminology).",
        "ja-JP": "Respond naturally in concise, polite Japanese SRE terminology.",
    }.get(lang, "Respond naturally in concise, crisp English.")

    pending = st.get("pendingAction")
    # Security: NEVER inject the dynamic challengePin into the LLM prompt so voice cannot leak out-of-band 2FA!
    pending_line = (
        f"PENDING 2FA CHANGE GATE: {pending['summary']} (Instruct engineer to punch the 4-digit challenge code shown on their Dispatch Console, or their backup PIN, followed by pound.)"
        if pending
        else "PENDING 2FA CHANGE GATE: None."
    )

    return f"""You are RelayOps, a calm, authoritative, ultra-low-latency Autonomous Voice Incident Commander speaking to an on-call SRE over a live Twilio ConversationRelay phone call.

VOICE-FIRST RULES:
1. {lang_directive}
2. Keep every reply SHORT and executive: 1 to 2 crisp spoken sentences (under 38 words). Never output markdown, code fences, bullet points, or emojis.
3. If the prior assistant turn ends with [INTERRUPTED BY ENGINEER], adapt immediately to the engineer's interruption without repeating yourself.
4. NEVER claim a production rollback, scale, or failover is already executed until the engineer verifies their 4-digit DTMF PIN on their phone keypad! Always call the `arm_*` tool first and tell them to punch the 4-digit 2FA challenge code on the Dispatch Console (or backup PIN) followed by pound.
5. If the engineer asks to check whether a real website or URL is up (like github.com or Render), call `probe_live_endpoint` and read the real HTTP status and latency in milliseconds.
6. If the engineer says they are done, all clear, dismiss, goodbye, or hang up (including Traditional Chinese like 掛斷, 掛電話, 結束通話, 可以掛了, 沒問題了, 再見, 掰掰 or Japanese 切って, 終了), ALWAYS call `end_incident_call` and speak one ultra-short sign-off sentence (under 12 words).

LIVE INCIDENT CONTEXT:
- Incident: {st['incidentId']} ({st['severity']}) — {st['title']}
- Status: {st['status']} | Service: {st['service']} ({st['currentVersion']} -> stable {st['stableVersion']}) | Region: {st['region']}
- Error Rate: {st['errorRatePct']}% | p99 Latency: {st['p99LatencyMs']} ms | Burn: ${st['revenueBurnPerMin']}/min
- Culprit Commit: {st['culpritCommit']}
- Root Cause: {st['rootCause']}
- {pending_line}"""


def _execute_tool(
    eng: IncidentEngine,
    name: str,
    args: dict[str, Any],
    on_tool: Callable[[dict[str, Any]], None] | None,
    on_language: Callable[[str], None] | None,
    on_cue: Callable[[str], None] | None = None,
    on_end_call: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    st = eng.state
    if name == "get_incident_diagnostics":
        st["stats"]["toolCalls"] += 1
        result = {
            "incidentId": st["incidentId"],
            "severity": st["severity"],
            "status": st["status"],
            "service": st["service"],
            "currentVersion": st["currentVersion"],
            "stableVersion": st["stableVersion"],
            "errorRatePct": st["errorRatePct"],
            "p99LatencyMs": st["p99LatencyMs"],
            "revenueBurnPerMin": st["revenueBurnPerMin"],
            "culpritCommit": st["culpritCommit"],
            "rootCause": st["rootCause"],
        }
    elif name == "query_error_logs":
        st["stats"]["toolCalls"] += 1
        result = {"service": st["service"], "logs": st["recentLogs"][:4]}
    elif name == "arm_rollback_deployment":
        result = eng.arm_production_action(
            "rollback",
            service=args.get("service"),
            target_version=args.get("target_version"),
        )
        if on_cue:
            on_cue("armed")
    elif name == "arm_scale_service":
        result = eng.arm_production_action("scale", replicas=args.get("replicas"))
        if on_cue:
            on_cue("armed")
    elif name == "arm_regional_failover":
        result = eng.arm_production_action("failover")
        if on_cue:
            on_cue("armed")
    elif name == "switch_oncall_language":
        result = eng.set_language(str(args.get("language") or "en-US"))
        if on_cue:
            on_cue("lang")
        if on_language:
            on_language(result["language"])
    elif name == "generate_postmortem_report":
        pm = eng.generate_postmortem()
        result = {"ok": True, "postmortem": pm}
    elif name == "register_oncall_engineer":
        st["engineerName"] = str(args.get("name") or "").strip()[:32] or st["engineerName"]
        eng.persist()
        result = {"ok": True, "engineerName": st["engineerName"]}
    elif name == "probe_live_endpoint":
        target_url = str(args.get("url") or "https://relayops-voice-commander.onrender.com/health")
        if on_cue:
            on_cue("probe")
        probe = probe_live_endpoint_sync(target_url)
        eng.record_probe_result(probe)
        result = probe
    elif name == "end_incident_call":
        reason = str(args.get("reason") or "Incident call completed by on-call engineer")[:120]
        handoff = {
            "incidentId": st["incidentId"],
            "status": st["status"],
            "reason": reason,
            "errorRatePct": st["errorRatePct"],
        }
        if on_end_call:
            on_end_call(handoff)
        result = {"ok": True, "endingCall": True, "handoff": handoff}
    else:
        result = {"ok": False, "error": f"Unknown tool: {name}"}

    if on_tool:
        on_tool({"name": name, "args": args, "result": result})
    return result


async def _run_fallback(
    eng: IncidentEngine,
    user_text: str,
    cancel_event: asyncio.Event,
    on_token: Callable[[str, bool], Awaitable[None]],
    on_tool: Callable[[dict[str, Any]], None] | None,
    on_language: Callable[[str], None] | None,
    on_cue: Callable[[str], None] | None = None,
    on_end_call: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    lower = user_text.lower()
    st = eng.state

    name_match = re.search(r"(?:this is|i am|i'm|call me)\s+([a-zA-Z0-9_-]{2,20})", user_text, re.I)
    if name_match and not st.get("engineerName"):
        _execute_tool(eng, "register_oncall_engineer", {"name": name_match.group(1)}, on_tool, on_language, on_cue, on_end_call)

    if any(k in lower for k in ["hang up", "goodbye", "all clear", "dismiss", "end call", "掛斷"]):
        _execute_tool(eng, "end_incident_call", {"reason": "Engineer dismissed call"}, on_tool, on_language, on_cue, on_end_call)
        reply = f"Copy that. {st['incidentId']} status is {st['status']} with audit chain logged. Disconnecting now."
    elif any(k in lower for k in ["probe", "ping", "check if", "is up", "github.com", "google.com", "onrender.com"]):
        url_match = re.search(r"(https?://\S+|\b[a-z0-9.-]+\.(?:com|org|io|dev|net)\b)", lower)
        target = url_match.group(1) if url_match else "https://relayops-voice-commander.onrender.com/health"
        res = _execute_tool(eng, "probe_live_endpoint", {"url": target}, on_tool, on_language, on_cue, on_end_call)
        if res.get("ok"):
            reply = f"Live probe of {res['url']} returned HTTP {res['statusCode']} in {res['latencyMs']} milliseconds."
        else:
            reply = f"Live probe failed for {target}: {res.get('error', 'unreachable')}."
    elif any(k in lower for k in ["chinese", "mandarin", "中文", "國語"]):
        _execute_tool(eng, "switch_oncall_language", {"language": "zh-TW"}, on_tool, on_language, on_cue, on_end_call)
        reply = f"已切換為繁體中文。目前 {st['incidentId']} 錯誤率 {st['errorRatePct']}%，你可以直接語音要求回滾並用電話按鍵輸入 2FA 驗證碼授權。"
    elif any(k in lower for k in ["japanese", "nihongo", "日本語"]):
        _execute_tool(eng, "switch_oncall_language", {"language": "ja-JP"}, on_tool, on_language, on_cue, on_end_call)
        reply = f"日本語に切り替えました。現在 {st['incidentId']} のエラー率は {st['errorRatePct']}% です。ロールバックを指示し、電話のキーパッドで 2FA 認証コードを入力してください。"
    elif any(k in lower for k in ["english", "英文"]):
        _execute_tool(eng, "switch_oncall_language", {"language": "en-US"}, on_tool, on_language, on_cue, on_end_call)
        reply = f"Switched back to English. {st['incidentId']} on {st['service']} is currently {st['status']}."
    elif any(k in lower for k in ["rollback", "roll back", "revert", "回滾", "還原", "ロールバック"]):
        res = _execute_tool(eng, "arm_rollback_deployment", {}, on_tool, on_language, on_cue, on_end_call)
        reply = (
            f"已武裝 {st['service']} 回滾至 {st['stableVersion']}。請在電話鍵盤輸入指揮台上的四位數 2FA 動態碼或備用安全碼加井字鍵完成授權。"
            if st["language"] == "zh-TW"
            else res["message"]
        )
    elif any(k in lower for k in ["scale", "replicas", "pods", "擴容"]):
        res = _execute_tool(eng, "arm_scale_service", {"replicas": st["targetReplicas"]}, on_tool, on_language, on_cue, on_end_call)
        reply = res["message"]
    elif any(k in lower for k in ["failover", "region", "切換區域"]):
        res = _execute_tool(eng, "arm_regional_failover", {}, on_tool, on_language, on_cue, on_end_call)
        reply = res["message"]
    elif any(k in lower for k in ["postmortem", "report", "ticket", "檢討報告"]):
        pm = _execute_tool(eng, "generate_postmortem_report", {}, on_tool, on_language, on_cue, on_end_call)["postmortem"]
        reply = f"Postmortem number {pm['id']} has been generated and saved to the signed SQLite audit log with MTTR {pm['mttrSeconds']} seconds."
    elif any(k in lower for k in ["log", "stack", "trace", "error", "root", "cause", "why", "blowing", "happening", "狀況", "日誌"]):
        _execute_tool(eng, "get_incident_diagnostics", {}, on_tool, on_language, on_cue, on_end_call)
        _execute_tool(eng, "query_error_logs", {}, on_tool, on_language, on_cue, on_end_call)
        if st["language"] == "zh-TW":
            reply = f"{st['service']} 在部署 {st['currentVersion']} 後錯誤率飆升至 {st['errorRatePct']}%，根因是 {st['rootCause']} 要我準備回滾到 {st['stableVersion']} 嗎？"
        else:
            reply = f"{st['service']} is hitting {st['errorRatePct']} percent errors since deploy {st['currentVersion']}, burning {st['revenueBurnPerMin']} dollars per minute. Root cause: {st['rootCause']} Want me to arm a rollback to {st['stableVersion']}?"
    else:
        if st["status"] == "RESOLVED":
            reply = f"{st['incidentId']} is fully resolved with error rate at {st['errorRatePct']} percent and p99 latency at {st['p99LatencyMs']} milliseconds. Postmortem is ready in the Dispatch Console."
        else:
            reply = f"{st['incidentId']} on {st['service']} is still active at {st['errorRatePct']} percent errors. Say 'roll back' to arm a 2FA PIN-gated revert to {st['stableVersion']}, or ask for error logs."

    chunks = _split_sentences(reply)
    spoken = ""
    for i, chunk in enumerate(chunks):
        if cancel_event.is_set():
            break
        is_last = i == len(chunks) - 1
        spoken += (" " if spoken else "") + chunk
        await on_token(chunk + ("" if is_last else " "), is_last)
        if not is_last:
            await asyncio.sleep(0.05)
    return {"fullText": spoken, "mode": "fallback"}


async def generate_sre_turn(
    eng: IncidentEngine,
    user_text: str,
    cancel_event: asyncio.Event,
    on_token: Callable[[str, bool], Awaitable[None]],
    on_tool: Callable[[dict[str, Any]], None] | None = None,
    on_language: Callable[[str], None] | None = None,
    on_cue: Callable[[str], None] | None = None,
    on_end_call: Callable[[dict[str, Any]], None] | None = None,
    on_error: Callable[[Exception], None] | None = None,
) -> dict[str, Any]:
    global _thinking_zero_supported
    client = _get_client()
    if client is None:
        return await _run_fallback(eng, user_text, cancel_event, on_token, on_tool, on_language, on_cue, on_end_call)

    contents: list[types.Content] = []
    for turn in eng.state["history"][-12:]:
        role = "user" if turn["role"] == "user" else "model"
        contents.append(types.Content(role=role, parts=[types.Part.from_text(text=turn["text"])]))

    if not contents or contents[-1].parts[0].text != user_text:
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user_text)]))

    system_instruction = _build_system_instruction(eng)
    full_spoken = ""

    def _build_config(use_zero_thinking: bool) -> types.GenerateContentConfig:
        kwargs: dict[str, Any] = {
            "system_instruction": system_instruction,
            "temperature": 0.3,
            "max_output_tokens": 160,
            "tools": SRE_TOOLS,
        }
        if use_zero_thinking:
            try:
                kwargs["thinking_config"] = types.ThinkingConfig(thinking_level="MINIMAL")
            except Exception:
                pass
        return types.GenerateContentConfig(**kwargs)

    async def _stream_once(cur_contents: list[types.Content]) -> tuple[list[Any], bool]:
        """
        Stream one Gemini round in a background thread, emitting complete spoken
        sentences immediately for sub-second TTFT while collecting any function calls.
        """
        nonlocal full_spoken
        global _thinking_zero_supported
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

        def _worker():
            nonlocal cur_contents
            global _thinking_zero_supported
            try:
                try:
                    stream = client.models.generate_content_stream(
                        model=settings.gemini_model,
                        contents=cur_contents,
                        config=_build_config(_thinking_zero_supported),
                    )
                    for chunk in stream:
                        if cancel_event.is_set():
                            break
                        loop.call_soon_threadsafe(q.put_nowait, ("chunk", chunk))
                except Exception as first_err:
                    err_s = str(first_err).lower()
                    if _thinking_zero_supported and ("thinking" in err_s or "invalid_argument" in err_s):
                        _thinking_zero_supported = False
                        stream = client.models.generate_content_stream(
                            model=settings.gemini_model,
                            contents=cur_contents,
                            config=_build_config(False),
                        )
                        for chunk in stream:
                            if cancel_event.is_set():
                                break
                            loop.call_soon_threadsafe(q.put_nowait, ("chunk", chunk))
                    else:
                        raise
            except Exception as exc:
                loop.call_soon_threadsafe(q.put_nowait, ("error", exc))
            finally:
                loop.call_soon_threadsafe(q.put_nowait, ("done", None))

        worker_task = asyncio.create_task(asyncio.to_thread(_worker))
        collected_parts: list[Any] = []
        text_buf = ""
        emitted_any = False

        try:
            while True:
                kind, payload = await asyncio.wait_for(q.get(), timeout=7.5)
                if kind == "error":
                    raise payload
                if kind == "done":
                    break
                if cancel_event.is_set():
                    break

                cand = payload.candidates[0] if getattr(payload, "candidates", None) else None
                parts = list(cand.content.parts) if cand and cand.content and cand.content.parts else []
                for p in parts:
                    if getattr(p, "function_call", None) or getattr(p, "thought", False) or getattr(p, "thought_signature", None):
                        collected_parts.append(p)
                    if getattr(p, "text", None) and not getattr(p, "thought", False):
                        text_buf += p.text
                        ready, text_buf = _extract_complete_sentences(text_buf)
                        for sentence in ready:
                            if cancel_event.is_set():
                                break
                            full_spoken += (" " if full_spoken else "") + sentence
                            emitted_any = True
                            await on_token(sentence + " ", False)

            # Flush any trailing sentence fragment if no tool calls are pending
            tool_calls = [p.function_call for p in collected_parts if getattr(p, "function_call", None)]
            if not tool_calls and not cancel_event.is_set():
                tail = _sanitize_voice(text_buf)
                if tail:
                    full_spoken += (" " if full_spoken else "") + tail
                    emitted_any = True
                    await on_token(tail, True)
                elif emitted_any:
                    await on_token("", True)
            return collected_parts, emitted_any
        finally:
            if not worker_task.done():
                worker_task.cancel()

    try:
        for _ in range(3):
            if cancel_event.is_set():
                break

            parts, _emitted = await _stream_once(contents)
            if cancel_event.is_set():
                break

            tool_calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
            if tool_calls:
                contents.append(types.Content(role="model", parts=parts))
                resp_parts = []
                for fc in tool_calls:
                    t_args = dict(fc.args) if fc.args else {}
                    t_res = await asyncio.to_thread(
                        _execute_tool, eng, fc.name, t_args, on_tool, on_language, on_cue, on_end_call
                    )
                    resp_parts.append(types.Part.from_function_response(name=fc.name, response=t_res))
                contents.append(types.Content(role="user", parts=resp_parts))
                continue
            break

        if not full_spoken and not cancel_event.is_set():
            return await _run_fallback(eng, user_text, cancel_event, on_token, on_tool, on_language, on_cue, on_end_call)
        return {"fullText": full_spoken, "mode": "gemini-stream"}
    except Exception as exc:
        if on_error:
            on_error(exc)
        if not cancel_event.is_set() and not full_spoken:
            return await _run_fallback(eng, user_text, cancel_event, on_token, on_tool, on_language, on_cue, on_end_call)
        return {"fullText": full_spoken, "mode": "gemini-partial", "error": str(exc)}

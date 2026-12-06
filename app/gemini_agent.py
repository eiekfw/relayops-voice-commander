"""
Google Gemini 3.5 Flash-Lite streaming voice orchestrator with SRE Function Calling,
Gemini 3.x thought_signature preservation, barge-in cancellation, and deterministic fallback.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any, Awaitable, Callable

from google import genai
from google.genai import types

from app.config import settings
from app.incident_engine import IncidentEngine

_client: genai.Client | None = None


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
                description="Arms a production rollback of the affected service to its last known stable version. Requires the engineer to confirm via 4-digit DTMF PIN on their phone keypad.",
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
                description="Arms horizontal pod autoscaling for the impacted service. Requires 4-digit DTMF PIN authorization.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "replicas": types.Schema(type=types.Type.INTEGER, description="Desired pod count"),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="arm_regional_failover",
                description="Arms a DNS traffic failover to the standby cloud region. Requires 4-digit DTMF PIN authorization.",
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


def _build_system_instruction(eng: IncidentEngine) -> str:
    st = eng.state
    lang = st.get("language", "en-US")
    lang_directive = {
        "zh-TW": "Respond naturally in concise Traditional Chinese (Taiwan SRE terminology).",
        "ja-JP": "Respond naturally in concise, polite Japanese SRE terminology.",
    }.get(lang, "Respond naturally in concise, crisp English.")

    pending = st.get("pendingAction")
    pending_line = (
        f"PENDING PIN-GATED ACTION: {pending['summary']} (Tell engineer to punch their 4-digit PIN + # on keypad; demo PIN is {settings.oncall_safety_pin}#)."
        if pending
        else "PENDING PIN-GATED ACTION: None."
    )

    return f"""You are RelayOps, a calm, authoritative, hands-free Autonomous Voice Incident Commander speaking to an on-call SRE over a live Twilio ConversationRelay phone call.

VOICE-FIRST RULES:
1. {lang_directive}
2. Keep every reply SHORT and executive: 1 to 3 crisp spoken sentences (under 45 words). Never output markdown, code fences, bullet points, or emojis.
3. If the prior assistant turn ends with [INTERRUPTED BY ENGINEER], adapt immediately to the engineer's interruption without repeating yourself.
4. NEVER claim a production rollback, scale, or failover is already executed until the engineer verifies their 4-digit DTMF PIN on their phone keypad! Always call the `arm_*` tool first and instruct them to dial `{settings.oncall_safety_pin}#` on their keypad.
5. Mention that pressing star (*) switches languages (English / Traditional Chinese / Japanese) if relevant.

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
    elif name == "arm_scale_service":
        result = eng.arm_production_action("scale", replicas=args.get("replicas"))
    elif name == "arm_regional_failover":
        result = eng.arm_production_action("failover")
    elif name == "switch_oncall_language":
        result = eng.set_language(str(args.get("language") or "en-US"))
        if on_language:
            on_language(result["language"])
    elif name == "generate_postmortem_report":
        pm = eng.generate_postmortem()
        result = {"ok": True, "postmortem": pm}
    elif name == "register_oncall_engineer":
        st["engineerName"] = str(args.get("name") or "").strip()[:32] or st["engineerName"]
        eng.persist()
        result = {"ok": True, "engineerName": st["engineerName"]}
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
) -> dict[str, Any]:
    lower = user_text.lower()
    st = eng.state

    name_match = re.search(r"(?:this is|i am|i'm|call me)\s+([a-zA-Z0-9_-]{2,20})", user_text, re.I)
    if name_match and not st.get("engineerName"):
        _execute_tool(eng, "register_oncall_engineer", {"name": name_match.group(1)}, on_tool, on_language)

    if any(k in lower for k in ["chinese", "mandarin", "中文", "國語"]):
        _execute_tool(eng, "switch_oncall_language", {"language": "zh-TW"}, on_tool, on_language)
        reply = f"已切換為繁體中文。目前 {st['incidentId']} 錯誤率 {st['errorRatePct']}%，你可以直接語音要求回滾並用電話按鍵輸入安全碼 {settings.oncall_safety_pin}# 授權。"
    elif any(k in lower for k in ["japanese", "nihongo", "日本語"]):
        _execute_tool(eng, "switch_oncall_language", {"language": "ja-JP"}, on_tool, on_language)
        reply = f"日本語に切り替えました。現在 {st['incidentId']} のエラー率は {st['errorRatePct']}% です。ロールバックを指示し、電話のキーパッドで {settings.oncall_safety_pin}# を入力してください。"
    elif any(k in lower for k in ["english", "英文"]):
        _execute_tool(eng, "switch_oncall_language", {"language": "en-US"}, on_tool, on_language)
        reply = f"Switched back to English. {st['incidentId']} on {st['service']} is currently {st['status']}."
    elif any(k in lower for k in ["rollback", "roll back", "revert", "回滾", "還原", "ロールバック"]):
        res = _execute_tool(eng, "arm_rollback_deployment", {}, on_tool, on_language)
        reply = (
            f"已武裝 {st['service']} 回滾至 {st['stableVersion']}。請在電話鍵盤輸入四位數安全碼 {settings.oncall_safety_pin}# 完成授權。"
            if st["language"] == "zh-TW"
            else res["message"] + f" Demo PIN is {' '.join(settings.oncall_safety_pin)} pound."
        )
    elif any(k in lower for k in ["scale", "replicas", "pods", "擴容"]):
        res = _execute_tool(eng, "arm_scale_service", {"replicas": st["targetReplicas"]}, on_tool, on_language)
        reply = res["message"] + f" Demo PIN is {' '.join(settings.oncall_safety_pin)} pound."
    elif any(k in lower for k in ["failover", "region", "切換區域"]):
        res = _execute_tool(eng, "arm_regional_failover", {}, on_tool, on_language)
        reply = res["message"] + f" Demo PIN is {' '.join(settings.oncall_safety_pin)} pound."
    elif any(k in lower for k in ["postmortem", "report", "ticket", "檢討報告"]):
        pm = _execute_tool(eng, "generate_postmortem_report", {}, on_tool, on_language)["postmortem"]
        reply = f"Postmortem number {pm['id']} has been generated and saved to the War Room audit log with root cause and MTTR {pm['mttrSeconds']} seconds."
    elif any(k in lower for k in ["log", "stack", "trace", "error", "root", "cause", "why", "blowing", "happening", "狀況", "日誌"]):
        _execute_tool(eng, "get_incident_diagnostics", {}, on_tool, on_language)
        _execute_tool(eng, "query_error_logs", {}, on_tool, on_language)
        if st["language"] == "zh-TW":
            reply = f"{st['service']} 在部署 {st['currentVersion']} 後錯誤率飆升至 {st['errorRatePct']}%，根因是 {st['rootCause']} 要我準備回滾到 {st['stableVersion']} 嗎？"
        else:
            reply = f"{st['service']} is hitting {st['errorRatePct']} percent errors since deploy {st['currentVersion']}—burning {st['revenueBurnPerMin']} dollars per minute. Root cause: {st['rootCause']} Want me to arm a rollback to {st['stableVersion']}?"
    else:
        if st["status"] == "RESOLVED":
            reply = f"{st['incidentId']} is fully resolved with error rate at {st['errorRatePct']} percent and p99 latency at {st['p99LatencyMs']} milliseconds. Postmortem is ready in the War Room."
        else:
            reply = f"{st['incidentId']} on {st['service']} is still active at {st['errorRatePct']} percent errors. Say 'roll back' to arm a PIN-gated revert to {st['stableVersion']}, or ask for error logs."

    chunks = _split_sentences(reply)
    spoken = ""
    for i, chunk in enumerate(chunks):
        if cancel_event.is_set():
            break
        is_last = i == len(chunks) - 1
        spoken += (" " if spoken else "") + chunk
        await on_token(chunk + ("" if is_last else " "), is_last)
        if not is_last:
            await asyncio.sleep(0.08)
    return {"fullText": spoken, "mode": "fallback"}


async def generate_sre_turn(
    eng: IncidentEngine,
    user_text: str,
    cancel_event: asyncio.Event,
    on_token: Callable[[str, bool], Awaitable[None]],
    on_tool: Callable[[dict[str, Any]], None] | None = None,
    on_language: Callable[[str], None] | None = None,
    on_error: Callable[[Exception], None] | None = None,
) -> dict[str, Any]:
    client = _get_client()
    if client is None:
        return await _run_fallback(eng, user_text, cancel_event, on_token, on_tool, on_language)

    contents: list[types.Content] = []
    for turn in eng.state["history"][-12:]:
        role = "user" if turn["role"] == "user" else "model"
        contents.append(types.Content(role=role, parts=[types.Part.from_text(text=turn["text"])]))

    if not contents or contents[-1].parts[0].text != user_text:
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user_text)]))

    system_instruction = _build_system_instruction(eng)
    full_spoken = ""

    def _call_gemini_sync(cur_contents: list[types.Content]):
        return client.models.generate_content(
            model=settings.gemini_model,
            contents=cur_contents,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.35,
                max_output_tokens=180,
                tools=SRE_TOOLS,
            ),
        )

    try:
        for _ in range(3):
            if cancel_event.is_set():
                break

            resp = await asyncio.wait_for(asyncio.to_thread(_call_gemini_sync, contents), timeout=7.5)
            if cancel_event.is_set():
                break

            cand_content = resp.candidates[0].content if resp.candidates else None
            parts = list(cand_content.parts) if cand_content and cand_content.parts else []

            tool_calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
            if tool_calls:
                # Preserve exact raw parts (including thought_signature required by Gemini 3.5)
                contents.append(types.Content(role="model", parts=parts))
                resp_parts = []
                for fc in tool_calls:
                    t_args = dict(fc.args) if fc.args else {}
                    t_res = _execute_tool(eng, fc.name, t_args, on_tool, on_language)
                    resp_parts.append(
                        types.Part.from_function_response(name=fc.name, response=t_res)
                    )
                contents.append(types.Content(role="user", parts=resp_parts))
                continue

            text_pieces = [
                p.text
                for p in parts
                if getattr(p, "text", None) and not getattr(p, "thought", False)
            ]
            raw_text = " ".join(text_pieces).strip()
            chunks = _split_sentences(raw_text)
            for idx, chunk in enumerate(chunks):
                if cancel_event.is_set():
                    break
                is_last = idx == len(chunks) - 1
                full_spoken += (" " if full_spoken else "") + chunk
                await on_token(chunk + ("" if is_last else " "), is_last)
            break

        if not full_spoken and not cancel_event.is_set():
            return await _run_fallback(eng, user_text, cancel_event, on_token, on_tool, on_language)
        return {"fullText": full_spoken, "mode": "gemini"}
    except Exception as exc:
        if on_error:
            on_error(exc)
        if not cancel_event.is_set() and not full_spoken:
            return await _run_fallback(eng, user_text, cancel_event, on_token, on_tool, on_language)
        return {"fullText": full_spoken, "mode": "gemini-partial", "error": str(exc)}

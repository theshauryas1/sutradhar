"""Central LLM Gateway & Google ADK BaseLlm integration."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncGenerator
from contextvars import ContextVar
from typing import Any, Protocol

import httpx
from google import genai
from google.adk.models._capabilities import LlmCapabilities
from google.adk.models.base_llm import BaseLlm
from google.adk.models.google_llm import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from google.genai.errors import APIError
from pydantic import PrivateAttr

from sutradhar.events import EventBus
from sutradhar.gateway.router import ModelRouter, NoEligibleModelError, RoutingDecision
from sutradhar.models import AgentRole, RoutingLogEntry

logger = logging.getLogger(__name__)

# Active project/task context propagated cleanly into ADK BaseLlm calls
_active_project_id: ContextVar[str | None] = ContextVar("sutradhar_project_id", default=None)
_active_task_id: ContextVar[str | None] = ContextVar("sutradhar_task_id", default=None)


def set_execution_context(
    project_id: str | None = None, task_id: str | None = None
) -> None:
    _active_project_id.set(project_id)
    _active_task_id.set(task_id)


class RoutingSink(Protocol):
    async def save_routing_log(self, entry: RoutingLogEntry) -> None: ...


class ModelInvokeFn(Protocol):
    def __call__(
        self, model_id: str, llm_request: LlmRequest, stream: bool
    ) -> AsyncGenerator[LlmResponse, None]: ...


def _is_rate_limit_error(exc: Exception) -> bool:
    text = str(exc).lower()
    if isinstance(exc, APIError) and getattr(exc, "code", None) in (429, 503):
        return getattr(exc, "code", None) == 429
    return "429" in text or "rate limit" in text or "quota" in text or "resource_exhausted" in text


def _is_retryable_model_error(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, ConnectionError, OSError)):
        return True
    if isinstance(exc, APIError):
        code = getattr(exc, "code", None)
        return code in (404, 408, 429, 500, 502, 503, 504)
    text = str(exc).lower()
    return any(
        token in text
        for token in (
            "429",
            "500",
            "502",
            "503",
            "504",
            "timeout",
            "unavailable",
            "rate limit",
            "quota",
            "resource_exhausted",
            "simulated",
        )
    )


class CentralLLMGateway:
    """Single entry point for all agent LLM traffic with automatic fallback & telemetry."""

    def __init__(
        self,
        router: ModelRouter | None = None,
        event_bus: EventBus | None = None,
        routing_sink: RoutingSink | None = None,
        genai_client: genai.Client | None = None,
        custom_invoker: ModelInvokeFn | None = None,
        timeout_seconds: float = 90.0,
    ) -> None:
        self.router = router or ModelRouter()
        self.event_bus = event_bus or EventBus()
        self.routing_sink = routing_sink
        self.timeout_seconds = timeout_seconds
        self._custom_invoker = custom_invoker
        self._genai_client = genai_client
        self._recent_logs: list[RoutingLogEntry] = []
        self._provider_locks: dict[str, asyncio.Lock] = {}
        self._provider_last_call: dict[str, float] = {}

    def _get_client(self) -> genai.Client:
        if self._genai_client is None:
            http_opts = types.HttpOptions(
                retry_options=types.HttpRetryOptions(attempts=1)
            )
            use_vertex = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in {"1", "true", "yes"}
            if use_vertex:
                project = os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("SUTRADHAR_GCP_PROJECT_ID")
                location = os.getenv("GOOGLE_CLOUD_VERTEX_LOCATION") or "global"
                self._genai_client = genai.Client(
                    vertexai=True,
                    project=project,
                    location=location,
                    http_options=http_opts,
                )
            else:
                api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
                if api_key:
                    self._genai_client = genai.Client(api_key=api_key, http_options=http_opts)
                else:
                    self._genai_client = genai.Client(http_options=http_opts)
        return self._genai_client

    async def _log_route(self, entry: RoutingLogEntry) -> None:
        self._recent_logs.append(entry)
        if len(self._recent_logs) > 300:
            self._recent_logs = self._recent_logs[-300:]
        if self.routing_sink is not None:
            await self.routing_sink.save_routing_log(entry)
        await self.event_bus.publish(
            event_type="router.decision",
            project_id=entry.project_id,
            payload=entry.model_dump(mode="json"),
        )

    def recent_logs(self, project_id: str | None = None, limit: int = 100) -> list[RoutingLogEntry]:
        items = [
            item
            for item in self._recent_logs
            if project_id is None or item.project_id == project_id
        ]
        return items[-limit:]

    async def _invoke_openai_compat(
        self, model_id: str, llm_request: LlmRequest, provider: str
    ) -> LlmResponse:
        if provider == "groq":
            endpoint = "https://api.groq.com/openai/v1/chat/completions"
            api_key = (os.getenv("GROQ_API_KEY") or "").strip()
            if not api_key:
                raise RuntimeError("GROQ_API_KEY is not configured for Groq provider.")
        else:
            endpoint = "https://integrate.api.nvidia.com/v1/chat/completions"
            if model_id.startswith("minimaxai/"):
                api_key = (os.getenv("NVIDIA_QA_API_KEY") or os.getenv("NVIDIA_API_KEY") or "").strip()
            else:
                api_key = (os.getenv("NVIDIA_API_KEY") or "").strip()
            if not api_key:
                raise RuntimeError("NVIDIA_API_KEY is not configured for NVIDIA NIM provider.")

        messages: list[dict[str, Any]] = []
        sys_inst = getattr(llm_request.config, "system_instruction", None) if llm_request.config else None
        if sys_inst:
            sys_text = (
                sys_inst
                if isinstance(sys_inst, str)
                else "\n".join(p.text for p in (getattr(sys_inst, "parts", None) or []) if getattr(p, "text", None))
            )
            if sys_text:
                messages.append({"role": "system", "content": sys_text})

        for content in llm_request.contents or []:
            role = "assistant" if content.role == "model" else "user"
            text_parts: list[str] = []
            tool_calls: list[dict[str, Any]] = []
            tool_responses: list[dict[str, Any]] = []

            for part in content.parts or []:
                if getattr(part, "text", None):
                    text_parts.append(part.text)
                fc = getattr(part, "function_call", None)
                if fc is not None:
                    tool_calls.append(
                        {
                            "id": fc.id or f"call_{fc.name}",
                            "type": "function",
                            "function": {
                                "name": fc.name,
                                "arguments": json.dumps(dict(fc.args or {})),
                            },
                        }
                    )
                fr = getattr(part, "function_response", None)
                if fr is not None:
                    tool_responses.append(
                        {
                            "role": "tool",
                            "tool_call_id": fr.id or f"call_{fr.name}",
                            "content": json.dumps(fr.response if fr.response is not None else {}),
                        }
                    )

            if tool_responses:
                messages.extend(tool_responses)
            else:
                msg: dict[str, Any] = {"role": role, "content": "\n".join(text_parts) if text_parts else ""}
                if tool_calls:
                    msg["tool_calls"] = tool_calls
                    if not msg["content"]:
                        msg["content"] = None
                messages.append(msg)

        tools_payload: list[dict[str, Any]] = []
        for tool_name, tool_obj in (llm_request.tools_dict or {}).items():
            decl = None
            get_decl = getattr(tool_obj, "_get_declaration", None)
            if callable(get_decl):
                decl = get_decl()
            params: dict[str, Any] = {"type": "object", "properties": {}}
            desc = ""
            if decl is not None:
                desc = getattr(decl, "description", "") or ""
                if getattr(decl, "parameters", None) is not None:
                    params = decl.parameters.model_dump(exclude_none=True)
                    # Convert uppercase Gemini Schema types (OBJECT/STRING) to JSON Schema lowercase
                    def _lower_types(obj: Any) -> Any:
                        if isinstance(obj, dict):
                            return {
                                k: (v.lower() if k == "type" and isinstance(v, str) else _lower_types(v))
                                for k, v in obj.items()
                            }
                        if isinstance(obj, list):
                            return [_lower_types(i) for i in obj]
                        return obj
                    params = _lower_types(params)
            tools_payload.append(
                {
                    "type": "function",
                    "function": {
                        "name": getattr(decl, "name", None) or tool_name,
                        "description": desc,
                        "parameters": params,
                    },
                }
            )

        body: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "max_tokens": 4096 if provider == "groq" else 16384,
            "stream": False,
        }
        if provider == "groq":
            body["temperature"] = 0.2
        else:
            body["seed"] = 0
            if model_id.startswith("minimaxai/"):
                body["temperature"] = 1
                body["top_p"] = 0.95
            elif model_id.startswith("nvidia/"):
                body["temperature"] = 0.6
                body["top_p"] = 0.95
            else:
                body["reasoning_effort"] = "low"
        if tools_payload:
            body["tools"] = tools_payload

        data: dict[str, Any] | None = None
        last_exc: Exception | None = None

        async def _send_with_retries() -> dict[str, Any]:
            nonlocal last_exc
            async with httpx.AsyncClient(timeout=90.0) as http:
                for attempt in range(4):
                    if provider == "groq":
                        last_ts = self._provider_last_call.get(model_id, 0.0)
                        elapsed = time.monotonic() - last_ts
                        if elapsed < 1.5:
                            await asyncio.sleep(1.5 - elapsed)
                    try:
                        resp = await http.post(
                            endpoint,
                            headers={"Authorization": f"Bearer {api_key}"},
                            json=body,
                        )
                        if provider == "groq":
                            self._provider_last_call[model_id] = time.monotonic()
                        if resp.status_code == 429 and attempt < 3:
                            ra_raw = resp.headers.get("retry-after")
                            try:
                                wait_s = min(max(float(ra_raw) + 0.5, 2.0), 35.0) if ra_raw else min(6.0 * (attempt + 1), 20.0)
                            except ValueError:
                                wait_s = min(6.0 * (attempt + 1), 20.0)
                            await asyncio.sleep(wait_s)
                            continue
                        if resp.status_code in {502, 503, 504} and attempt < 3:
                            await asyncio.sleep(1.5 * (attempt + 1))
                            continue
                        resp.raise_for_status()
                        return resp.json()
                    except httpx.TimeoutException as exc:
                        last_exc = exc
                        if attempt < 3:
                            await asyncio.sleep(1.5 * (attempt + 1))
                            continue
                        raise
            raise last_exc or RuntimeError(f"{provider} returned no response")

        if provider == "groq":
            lock = self._provider_locks.setdefault(model_id, asyncio.Lock())
            async with lock:
                data = await _send_with_retries()
        else:
            data = await _send_with_retries()

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        out_parts: list[types.Part] = []
        if message.get("content"):
            out_parts.append(types.Part.from_text(text=message["content"]))
        elif message.get("reasoning_content") and not (message.get("tool_calls")):
            out_parts.append(types.Part.from_text(text=message["reasoning_content"]))
        for tc in message.get("tool_calls") or []:
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                parsed_args = {}
            out_parts.append(
                types.Part(
                    function_call=types.FunctionCall(
                        id=tc.get("id") or f"call_{fn.get('name', 'tool')}",
                        name=fn.get("name", ""),
                        args=parsed_args,
                    )
                )
            )
        if not out_parts:
            out_parts.append(types.Part.from_text(text=""))

        usage = data.get("usage") or {}
        return LlmResponse(
            content=types.Content(role="model", parts=out_parts),
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=int(usage.get("prompt_tokens", 0)),
                candidates_token_count=int(usage.get("completion_tokens", 0)),
            ),
        )

    async def _invoke_single_model(
        self, model_id: str, llm_request: LlmRequest, stream: bool
    ) -> AsyncGenerator[LlmResponse, None]:
        if self._custom_invoker is not None:
            async for chunk in self._custom_invoker(model_id, llm_request, stream):
                yield chunk
            return

        provider = self.router.registry.get_model(model_id).provider
        if provider in {"nvidia_nim", "groq"}:
            yield await self._invoke_openai_compat(model_id, llm_request, provider)
            return

        req_copy = llm_request.model_copy(deep=True)
        req_copy.model = model_id
        gemini = Gemini(
            model=model_id,
            retry_options=types.HttpRetryOptions(attempts=1),
        )
        # Inject shared client onto cached property slot when supported
        client = self._get_client()
        gemini.__dict__["api_client"] = client
        async for resp in gemini.generate_content_async(req_copy, stream=stream):
            yield resp

    async def execute_adk_request(
        self,
        agent_role: AgentRole,
        llm_request: LlmRequest,
        stream: bool = False,
        project_id: str | None = None,
        task_id: str | None = None,
    ) -> AsyncGenerator[LlmResponse, None]:
        """Route an ADK LlmRequest through the ModelRouter with transparent fallback."""
        proj_id = project_id or _active_project_id.get()
        tsk_id = task_id or _active_task_id.get()
        has_tools = bool(llm_request.tools_dict)
        excluded: set[str] = set()
        last_error: Exception | None = None
        first_failure_reason: str | None = None

        while True:
            try:
                decision: RoutingDecision = self.router.select_model(
                    role=agent_role,
                    exclude_models=excluded,
                    require_tools=has_tools,
                )
            except NoEligibleModelError as no_model:
                if last_error is not None:
                    raise NoEligibleModelError(
                        role=agent_role,
                        attempted=no_model.attempted,
                        reason=f"{no_model.reason}; last_error={last_error}",
                    ) from last_error
                raise
            selected = decision.selected_model
            start = time.perf_counter()
            collected: list[LlmResponse] = []
            input_tokens = 0
            output_tokens = 0

            try:
                async with asyncio.timeout(self.timeout_seconds):
                    async for resp in self._invoke_single_model(
                        selected, llm_request, stream=stream
                    ):
                        if resp.usage_metadata:
                            input_tokens = resp.usage_metadata.prompt_token_count or input_tokens
                            output_tokens = (
                                resp.usage_metadata.candidates_token_count or output_tokens
                            )
                        collected.append(resp)

                latency_ms = (time.perf_counter() - start) * 1000.0
                cost = self.router.record_success(
                    selected,
                    latency_ms=latency_ms,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
                status = "fallback_success" if decision.pool_tier == "fallback" else "success"
                fallback_reason = (
                    (first_failure_reason or decision.fallback_reason)
                    if decision.pool_tier == "fallback"
                    else None
                )
                await self._log_route(
                    RoutingLogEntry(
                        project_id=proj_id,
                        task_id=tsk_id,
                        agent_role=agent_role.value,
                        requested_primary=decision.requested_primary,
                        selected_model=selected,
                        pool_tier=decision.pool_tier,
                        fallback_reason=fallback_reason,
                        status=status,
                        latency_ms=round(latency_ms, 2),
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        estimated_cost_usd=cost,
                    )
                )
                for resp in collected:
                    yield resp
                return

            except NoEligibleModelError:
                raise
            except Exception as exc:
                latency_ms = (time.perf_counter() - start) * 1000.0
                last_error = exc
                is_rl = _is_rate_limit_error(exc)
                self.router.record_failure(
                    selected,
                    error=str(exc),
                    is_quota_or_rate_limit=is_rl,
                )
                await self._log_route(
                    RoutingLogEntry(
                        project_id=proj_id,
                        task_id=tsk_id,
                        agent_role=agent_role.value,
                        requested_primary=decision.requested_primary,
                        selected_model=selected,
                        pool_tier=decision.pool_tier,
                        fallback_reason=str(exc)[:200],
                        status="error",
                        latency_ms=round(latency_ms, 2),
                    )
                )
                if not _is_retryable_model_error(exc):
                    raise
                if first_failure_reason is None:
                    condensed = " ".join(str(exc).split())
                    if "429 RESOURCE_EXHAUSTED" in condensed:
                        condensed = "429 RESOURCE_EXHAUSTED"
                    elif "503 UNAVAILABLE" in condensed:
                        condensed = "503 UNAVAILABLE"
                    first_failure_reason = f"{selected}: {condensed[:140]}"
                excluded.add(selected)
                logger.warning(
                    "Gateway failover for role=%s failed_model=%s err=%s",
                    agent_role.value,
                    selected,
                    exc,
                )

    async def generate_text(
        self,
        agent_role: AgentRole,
        prompt: str,
        system_instruction: str | None = None,
        response_mime_type: str | None = None,
        response_json_schema: dict[str, Any] | None = None,
        project_id: str | None = None,
        task_id: str | None = None,
    ) -> tuple[str, str]:
        """Convenience text/JSON generation routed through the Central Gateway."""
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type=response_mime_type,
            response_schema=response_json_schema,
        )
        req = LlmRequest(
            model=self.router.registry.get_policy(agent_role).primary_model,
            contents=[
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=prompt)],
                )
            ],
            config=config,
        )
        chunks: list[str] = []
        used_model = req.model or ""
        async for resp in self.execute_adk_request(
            agent_role=agent_role,
            llm_request=req,
            stream=False,
            project_id=project_id,
            task_id=task_id,
        ):
            if resp.model_version:
                used_model = resp.model_version
            if resp.content and resp.content.parts:
                for part in resp.content.parts:
                    if part.text:
                        chunks.append(part.text)
        # Prefer selected model id from latest routing log when available
        for entry in reversed(self._recent_logs):
            if entry.agent_role == agent_role.value and entry.status in (
                "success",
                "fallback_success",
            ):
                used_model = entry.selected_model
                break
        return "".join(chunks), used_model

    def as_adk_llm(
        self,
        role: AgentRole,
        project_id: str | None = None,
        task_id: str | None = None,
    ) -> GatewayRoutedLlm:
        policy = self.router.registry.get_policy(role)
        llm = GatewayRoutedLlm(
            model=policy.primary_model,
            agent_role=role,
            project_id=project_id,
            task_id=task_id,
        )
        llm.bind_gateway(self)
        return llm


class GatewayRoutedLlm(BaseLlm):
    """Google ADK BaseLlm implementation routing every request through CentralLLMGateway."""

    agent_role: AgentRole
    project_id: str | None = None
    task_id: str | None = None
    _gateway: CentralLLMGateway | None = PrivateAttr(default=None)

    def bind_gateway(self, gateway: CentralLLMGateway) -> None:
        self._gateway = gateway

    @property
    def capabilities(self) -> LlmCapabilities:
        return LlmCapabilities(output_schema_and_tools=True)

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        if self._gateway is None:
            raise RuntimeError(
                "GatewayRoutedLlm must be bound to a CentralLLMGateway via bind_gateway()."
            )
        async for resp in self._gateway.execute_adk_request(
            agent_role=self.agent_role,
            llm_request=llm_request,
            stream=stream,
            project_id=self.project_id,
            task_id=self.task_id,
        ):
            yield resp

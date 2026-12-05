"""Tests for Central LLM Gateway & Model Router (disjoint pools, isolation, failover)."""

from __future__ import annotations

import json

import pytest
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import ValidationError

from sutradhar.gateway.client import CentralLLMGateway
from sutradhar.gateway.registry import (
    AgentModelPolicy,
    ModelPoolConfig,
    ModelRegistry,
    default_pool_config,
)
from sutradhar.gateway.router import ModelRouter, NoEligibleModelError
from sutradhar.models import AgentRole


def test_default_pool_disjoint_and_coding_qa_isolated() -> None:
    registry = ModelRegistry(default_pool_config())
    verification = registry.verify_disjoint_pools()
    assert verification["disjoint_verified"] is True
    assert verification["overlap"] == []
    assert verification["coding_qa_isolated"] is True


def test_pool_overlap_rejected() -> None:
    cfg = default_pool_config()
    bad_policies = dict(cfg.policies)
    # Assign QA primary model into Coding fallback pool -> must raise PoolOverlapError
    bad_policies[AgentRole.CODING] = AgentModelPolicy(
        role=AgentRole.CODING,
        primary_model="gemini-4-neon",
        fallback_models=["gemini-3.8-flash"],
    )
    with pytest.raises(ValidationError, match="Global pool isolation violated"):
        ModelPoolConfig(models=cfg.models, policies=bad_policies)


def test_coding_and_qa_cannot_share_fallback_model() -> None:
    cfg = default_pool_config()
    bad_policies = dict(cfg.policies)
    bad_policies[AgentRole.CODING] = AgentModelPolicy(
        role=AgentRole.CODING,
        primary_model="gemini-4-neon",
        fallback_models=["gemini-3.5-flash-lite"],
    )
    bad_policies[AgentRole.QA] = AgentModelPolicy(
        role=AgentRole.QA,
        primary_model="gemini-3.8-flash",
        fallback_models=["gemini-3.5-flash-lite"],
    )
    with pytest.raises(ValidationError, match="Coding and Independent QA"):
        ModelPoolConfig(models=cfg.models, policies=bad_policies)


def test_router_automatic_fallback_and_exhaustion() -> None:
    router = ModelRouter()
    d1 = router.select_model(AgentRole.CODING)
    assert d1.selected_model == "gemini-4-neon"
    assert d1.pool_tier == "primary"

    router.set_simulated_outage("gemini-4-neon", True, "429 quota")
    d2 = router.select_model(AgentRole.CODING)
    assert d2.selected_model == "gemini-3.5-flash"
    assert d2.pool_tier == "fallback"
    assert d2.fallback_reason is not None

    # Coding with require_tools=True skips gemma-4-31b-it (supports_tools=False)
    router.set_simulated_outage("gemini-3.5-flash", True, "503 unavailable")
    with pytest.raises(NoEligibleModelError):
        router.select_model(AgentRole.CODING, require_tools=True)

    # Without tools, gemma-4-31b-it is eligible
    d3 = router.select_model(AgentRole.CODING, require_tools=False)
    assert d3.selected_model == "gemma-4-31b-it"


@pytest.mark.asyncio
async def test_gateway_transparent_failover_on_runtime_error() -> None:
    calls: list[str] = []

    async def fake_invoker(model_id: str, req: LlmRequest, stream: bool):
        calls.append(model_id)
        if model_id == "gemini-4-neon":
            raise RuntimeError("503 Service Unavailable")
        yield LlmResponse(
            content=types.Content(
                role="model",
                parts=[types.Part.from_text(text=json.dumps({"ok": True}))],
            ),
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=120, candidates_token_count=30
            ),
        )

    gateway = CentralLLMGateway(custom_invoker=fake_invoker)
    text, used = await gateway.generate_text(
        agent_role=AgentRole.CODING,
        prompt="Generate module",
        project_id="proj_test",
    )
    assert used == "gemini-3.5-flash"
    assert calls == ["gemini-4-neon", "gemini-3.5-flash"]
    assert '"ok": true' in text
    logs = gateway.recent_logs(project_id="proj_test")
    assert [log.status for log in logs] == ["error", "fallback_success"]

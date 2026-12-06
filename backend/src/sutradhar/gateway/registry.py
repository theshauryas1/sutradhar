"""Model registry enforcing disjoint primary (P) and fallback (F) pools."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from sutradhar.models import AgentRole


class PoolOverlapError(ValueError):
    """Raised when any model exists in both Primary (P) and Fallback (F) pools."""


class RoleIsolationError(ValueError):
    """Raised when Coding and Independent QA share a primary or fallback model."""


class ModelDefinition(BaseModel):
    model_id: str
    display_name: str
    pool: Literal["primary", "fallback"]
    provider: str = "google_gemini"
    input_cost_per_1m_usd: float = 0.25
    output_cost_per_1m_usd: float = 1.00
    supports_tools: bool = True
    max_rpm: int = 60


class AgentModelPolicy(BaseModel):
    role: AgentRole
    primary_model: str
    fallback_models: list[str] = Field(default_factory=list)


class ModelPoolConfig(BaseModel):
    """Validated model registry configuration guaranteeing P ∩ F = ∅."""

    models: dict[str, ModelDefinition]
    policies: dict[AgentRole, AgentModelPolicy]

    @model_validator(mode="after")
    def validate_invariants(self) -> ModelPoolConfig:
        primary_models = {
            m.model_id for m in self.models.values() if m.pool == "primary"
        }
        fallback_models = {
            m.model_id for m in self.models.values() if m.pool == "fallback"
        }

        # Check policies also do not cross-assign primary/fallback models
        policy_primaries = {p.primary_model for p in self.policies.values()}
        policy_fallbacks = {
            fb for p in self.policies.values() for fb in p.fallback_models
        }

        all_primary = primary_models | policy_primaries
        all_fallback = fallback_models | policy_fallbacks

        overlap = all_primary & all_fallback
        if overlap:
            raise PoolOverlapError(
                f"Global pool isolation violated (P ∩ F != ∅). Overlapping models: {sorted(overlap)}"
            )

        for role, policy in self.policies.items():
            if policy.primary_model not in self.models:
                raise ValueError(
                    f"Unknown primary model {policy.primary_model!r} for role {role.value}"
                )
            if self.models[policy.primary_model].pool != "primary":
                raise PoolOverlapError(
                    f"Primary model {policy.primary_model!r} for role {role.value} is not in primary pool P"
                )
            for fb in policy.fallback_models:
                if fb not in self.models:
                    raise ValueError(
                        f"Unknown fallback model {fb!r} for role {role.value}"
                    )
                if self.models[fb].pool != "fallback":
                    raise PoolOverlapError(
                        f"Fallback model {fb!r} for role {role.value} is not in fallback pool F"
                    )

        # Enforce strict Coding vs Independent QA separation in both P and F
        coding_policy = self.policies.get(AgentRole.CODING)
        qa_policy = self.policies.get(AgentRole.QA)
        if coding_policy and qa_policy:
            coding_set = {coding_policy.primary_model, *coding_policy.fallback_models}
            qa_set = {qa_policy.primary_model, *qa_policy.fallback_models}
            shared = coding_set & qa_set
            if shared:
                raise RoleIsolationError(
                    f"Coding and Independent QA agents must not share models: {sorted(shared)}"
                )

        return self


def default_pool_config() -> ModelPoolConfig:
    """Default Sutradhar model allocation: Groq GPT-OSS 120B (Planning/Coding) + GPT-OSS 20B (QA/Security)."""
    models = {
        # Primary Pool (P)
        "openai/gpt-oss-120b": ModelDefinition(
            model_id="openai/gpt-oss-120b",
            display_name="GPT-OSS 120B (Groq)",
            pool="primary",
            provider="groq",
            input_cost_per_1m_usd=0.15,
            output_cost_per_1m_usd=0.60,
        ),
        "openai/gpt-oss-20b": ModelDefinition(
            model_id="openai/gpt-oss-20b",
            display_name="GPT-OSS 20B (Groq)",
            pool="primary",
            provider="groq",
            input_cost_per_1m_usd=0.05,
            output_cost_per_1m_usd=0.20,
        ),
        # Fallback Pool (F) — strictly disjoint from P (P ∩ F = ∅)
        "qwen/qwen3.8-27b": ModelDefinition(
            model_id="qwen/qwen3.8-27b",
            display_name="Qwen 3.8 27B (Groq)",
            pool="fallback",
            provider="groq",
            input_cost_per_1m_usd=0.10,
            output_cost_per_1m_usd=0.30,
        ),
        "minimaxai/minimax-m3.1-flash": ModelDefinition(
            model_id="minimaxai/minimax-m3.1-flash",
            display_name="MiniMax M3.1 Flash (NVIDIA NIM)",
            pool="fallback",
            provider="nvidia_nim",
            input_cost_per_1m_usd=0.20,
            output_cost_per_1m_usd=0.80,
        ),
        "nvidia/nemotron-3.5-lightning-30b-a3b": ModelDefinition(
            model_id="nvidia/nemotron-3.5-lightning-30b-a3b",
            display_name="Nemotron 3.5 Lightning 30B (NVIDIA NIM)",
            pool="fallback",
            provider="nvidia_nim",
            input_cost_per_1m_usd=0.10,
            output_cost_per_1m_usd=0.30,
        ),
        "gemini-3.5-flash-lite": ModelDefinition(
            model_id="gemini-3.5-flash-lite",
            display_name="Gemini 3.5 Flash-Lite",
            pool="fallback",
            input_cost_per_1m_usd=0.10,
            output_cost_per_1m_usd=0.40,
        ),
    }

    # Note: Coding set and QA/Security set are completely disjoint
    policies = {
        AgentRole.CONCIERGE: AgentModelPolicy(
            role=AgentRole.CONCIERGE,
            primary_model="openai/gpt-oss-120b",
            fallback_models=["qwen/qwen3.8-27b", "minimaxai/minimax-m3.1-flash"],
        ),
        AgentRole.INPUT_PROCESSOR: AgentModelPolicy(
            role=AgentRole.INPUT_PROCESSOR,
            primary_model="openai/gpt-oss-120b",
            fallback_models=["qwen/qwen3.8-27b", "minimaxai/minimax-m3.1-flash"],
        ),
        AgentRole.PLANNER: AgentModelPolicy(
            role=AgentRole.PLANNER,
            primary_model="openai/gpt-oss-120b",
            fallback_models=["qwen/qwen3.8-27b", "minimaxai/minimax-m3.1-flash"],
        ),
        AgentRole.ENGINEERING_MANAGER: AgentModelPolicy(
            role=AgentRole.ENGINEERING_MANAGER,
            primary_model="openai/gpt-oss-120b",
            fallback_models=["qwen/qwen3.8-27b", "minimaxai/minimax-m3.1-flash"],
        ),
        AgentRole.CODING: AgentModelPolicy(
            role=AgentRole.CODING,
            primary_model="openai/gpt-oss-120b",
            fallback_models=["qwen/qwen3.8-27b", "minimaxai/minimax-m3.1-flash"],
        ),
        AgentRole.DATA_ANALYTICS: AgentModelPolicy(
            role=AgentRole.DATA_ANALYTICS,
            primary_model="openai/gpt-oss-120b",
            fallback_models=["qwen/qwen3.8-27b", "minimaxai/minimax-m3.1-flash"],
        ),
        AgentRole.QA: AgentModelPolicy(
            role=AgentRole.QA,
            primary_model="openai/gpt-oss-20b",
            fallback_models=["nvidia/nemotron-3.5-lightning-30b-a3b", "gemini-3.5-flash-lite"],
        ),
        AgentRole.SECURITY: AgentModelPolicy(
            role=AgentRole.SECURITY,
            primary_model="openai/gpt-oss-20b",
            fallback_models=["nvidia/nemotron-3.5-lightning-30b-a3b", "gemini-3.5-flash-lite"],
        ),
        AgentRole.DEVOPS: AgentModelPolicy(
            role=AgentRole.DEVOPS,
            primary_model="openai/gpt-oss-120b",
            fallback_models=["qwen/qwen3.8-27b", "minimaxai/minimax-m3.1-flash"],
        ),
    }

    return ModelPoolConfig(models=models, policies=policies)


class ModelRegistry:
    """Thread-safe wrapper around ModelPoolConfig with invariant verification."""

    def __init__(self, config: ModelPoolConfig | None = None) -> None:
        self._config = config or default_pool_config()

    @property
    def config(self) -> ModelPoolConfig:
        return self._config

    def replace_config(self, new_config: ModelPoolConfig) -> None:
        # Pydantic validator runs on ModelPoolConfig; re-validate defensively
        ModelPoolConfig.model_validate(new_config.model_dump())
        self._config = new_config

    def get_policy(self, role: AgentRole) -> AgentModelPolicy:
        return self._config.policies[role]

    def get_model(self, model_id: str) -> ModelDefinition:
        return self._config.models[model_id]

    def primary_pool(self) -> list[ModelDefinition]:
        return [m for m in self._config.models.values() if m.pool == "primary"]

    def fallback_pool(self) -> list[ModelDefinition]:
        return [m for m in self._config.models.values() if m.pool == "fallback"]

    def verify_disjoint_pools(self) -> dict[str, object]:
        primary_ids = sorted(m.model_id for m in self.primary_pool())
        fallback_ids = sorted(m.model_id for m in self.fallback_pool())
        overlap = sorted(set(primary_ids) & set(fallback_ids))
        coding = self._config.policies[AgentRole.CODING]
        qa = self._config.policies[AgentRole.QA]
        coding_all = {coding.primary_model, *coding.fallback_models}
        qa_all = {qa.primary_model, *qa.fallback_models}
        return {
            "disjoint_verified": len(overlap) == 0,
            "overlap": overlap,
            "primary_pool": primary_ids,
            "fallback_pool": fallback_ids,
            "coding_qa_isolated": len(coding_all & qa_all) == 0,
        }

    def estimate_cost_usd(
        self, model_id: str, input_tokens: int, output_tokens: int
    ) -> float:
        model = self._config.models.get(model_id)
        if not model:
            return 0.0
        return round(
            (input_tokens / 1_000_000.0) * model.input_cost_per_1m_usd
            + (output_tokens / 1_000_000.0) * model.output_cost_per_1m_usd,
            6,
        )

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
    """Default Sutradhar model allocation satisfying P ∩ F = ∅ and Coding ≠ QA."""
    models = {
        # Primary Pool (P) — matched to Sutradhar spec
        "gemini-4-neon": ModelDefinition(
            model_id="gemini-4-neon",
            display_name="Gemini 4 Neon",
            pool="primary",
            input_cost_per_1m_usd=1.25,
            output_cost_per_1m_usd=5.00,
        ),
        "gemini-4-hydrogen": ModelDefinition(
            model_id="gemini-4-hydrogen",
            display_name="Gemini 4 Hydrogen",
            pool="primary",
            input_cost_per_1m_usd=0.50,
            output_cost_per_1m_usd=2.00,
        ),
        "gemini-3.8-flash": ModelDefinition(
            model_id="gemini-3.8-flash",
            display_name="Gemini 3.8 Flash",
            pool="primary",
            input_cost_per_1m_usd=0.30,
            output_cost_per_1m_usd=1.20,
        ),
        "gemini-4-carbon": ModelDefinition(
            model_id="gemini-4-carbon",
            display_name="Gemini 4 Carbon",
            pool="primary",
            input_cost_per_1m_usd=2.00,
            output_cost_per_1m_usd=8.00,
        ),
        # Fallback Pool (F) — strictly disjoint from P (P ∩ F = ∅)
        "gemini-3.5-flash": ModelDefinition(
            model_id="gemini-3.5-flash",
            display_name="Gemini 3.5 Flash",
            pool="fallback",
            input_cost_per_1m_usd=0.25,
            output_cost_per_1m_usd=1.00,
        ),
        "gemini-3.5-flash-lite": ModelDefinition(
            model_id="gemini-3.5-flash-lite",
            display_name="Gemini 3.5 Flash-Lite",
            pool="fallback",
            input_cost_per_1m_usd=0.10,
            output_cost_per_1m_usd=0.40,
        ),
        "gemini-3.1-flash-lite": ModelDefinition(
            model_id="gemini-3.1-flash-lite",
            display_name="Gemini 3.1 Flash-Lite",
            pool="fallback",
            input_cost_per_1m_usd=0.08,
            output_cost_per_1m_usd=0.32,
        ),
        "gemma-4-31b-it": ModelDefinition(
            model_id="gemma-4-31b-it",
            display_name="Gemma 4 31B IT",
            pool="fallback",
            input_cost_per_1m_usd=0.12,
            output_cost_per_1m_usd=0.36,
            supports_tools=False,
        ),
        "gemma-4-26b-a4b-it": ModelDefinition(
            model_id="gemma-4-26b-a4b-it",
            display_name="Gemma 4 26B MoE IT",
            pool="fallback",
            input_cost_per_1m_usd=0.09,
            output_cost_per_1m_usd=0.27,
            supports_tools=False,
        ),
    }

    # Note: Coding fallback set and QA fallback set are also completely disjoint
    policies = {
        AgentRole.CONCIERGE: AgentModelPolicy(
            role=AgentRole.CONCIERGE,
            primary_model="gemini-4-hydrogen",
            fallback_models=["gemini-3.5-flash-lite", "gemma-4-31b-it"],
        ),
        AgentRole.INPUT_PROCESSOR: AgentModelPolicy(
            role=AgentRole.INPUT_PROCESSOR,
            primary_model="gemini-4-hydrogen",
            fallback_models=["gemini-3.5-flash", "gemini-3.5-flash-lite"],
        ),
        AgentRole.PLANNER: AgentModelPolicy(
            role=AgentRole.PLANNER,
            primary_model="gemini-4-hydrogen",
            fallback_models=["gemini-3.5-flash", "gemini-3.5-flash-lite"],
        ),
        AgentRole.ENGINEERING_MANAGER: AgentModelPolicy(
            role=AgentRole.ENGINEERING_MANAGER,
            primary_model="gemini-4-hydrogen",
            fallback_models=["gemini-3.5-flash", "gemini-3.5-flash-lite"],
        ),
        AgentRole.CODING: AgentModelPolicy(
            role=AgentRole.CODING,
            primary_model="gemini-4-neon",
            fallback_models=["gemini-3.5-flash", "gemma-4-31b-it"],
        ),
        AgentRole.DATA_ANALYTICS: AgentModelPolicy(
            role=AgentRole.DATA_ANALYTICS,
            primary_model="gemini-4-hydrogen",
            fallback_models=["gemini-3.5-flash-lite", "gemma-4-26b-a4b-it"],
        ),
        AgentRole.QA: AgentModelPolicy(
            role=AgentRole.QA,
            primary_model="gemini-3.8-flash",
            fallback_models=["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        ),
        AgentRole.SECURITY: AgentModelPolicy(
            role=AgentRole.SECURITY,
            primary_model="gemini-4-carbon",
            fallback_models=["gemini-3.5-flash", "gemma-4-31b-it"],
        ),
        AgentRole.DEVOPS: AgentModelPolicy(
            role=AgentRole.DEVOPS,
            primary_model="gemini-4-hydrogen",
            fallback_models=["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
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

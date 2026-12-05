"""Model Router: health tracking, circuit breaking, and automatic fallback selection."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from sutradhar.gateway.registry import ModelRegistry
from sutradhar.models import AgentRole


class ModelStatus(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    CIRCUIT_OPEN = "circuit_open"
    QUOTA_EXHAUSTED = "quota_exhausted"
    SIMULATED_DOWN = "simulated_down"


class NoEligibleModelError(RuntimeError):
    """Raised when primary and all fallback models for an agent role are unavailable."""

    def __init__(self, role: AgentRole, attempted: list[str], reason: str) -> None:
        self.role = role
        self.attempted = attempted
        self.reason = reason
        super().__init__(
            f"All models unavailable for {role.value} (attempted={attempted}): {reason}"
        )


class ModelHealthState(BaseModel):
    model_id: str
    pool: Literal["primary", "fallback"]
    status: ModelStatus = ModelStatus.HEALTHY
    consecutive_failures: int = 0
    total_requests: int = 0
    total_failures: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0
    avg_latency_ms: float = 0.0
    remaining_quota: int = 1000
    cooldown_until: datetime | None = None
    last_error: str | None = None
    simulated_down: bool = False
    simulated_reason: str | None = None


class RoutingDecision(BaseModel):
    agent_role: AgentRole
    requested_primary: str
    selected_model: str
    pool_tier: Literal["primary", "fallback"]
    fallback_reason: str | None = None
    candidates_checked: list[str] = Field(default_factory=list)


class ModelRouter:
    """Central routing engine enforcing pool disjointness, health checks, and failovers."""

    def __init__(
        self,
        registry: ModelRegistry | None = None,
        failure_threshold: int = 2,
        cooldown_seconds: int = 45,
    ) -> None:
        self.registry = registry or ModelRegistry()
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._health: dict[str, ModelHealthState] = {
            model_id: ModelHealthState(model_id=model_id, pool=defn.pool)
            for model_id, defn in self.registry.config.models.items()
        }

    def _now(self) -> datetime:
        return datetime.now(UTC)

    def is_model_available(
        self, model_id: str, require_tools: bool = False
    ) -> tuple[bool, str | None]:
        state = self._health.get(model_id)
        if not state:
            return False, "model_not_registered"

        defn = self.registry.get_model(model_id)
        if require_tools and not defn.supports_tools:
            return False, "model_lacks_tool_support"

        if state.simulated_down:
            return False, state.simulated_reason or "simulated_outage"

        if state.remaining_quota <= 0:
            return False, "quota_exhausted"

        if state.status in (ModelStatus.CIRCUIT_OPEN, ModelStatus.QUOTA_EXHAUSTED):
            if state.cooldown_until and self._now() >= state.cooldown_until:
                # Half-open recovery probe
                state.status = ModelStatus.DEGRADED
                state.cooldown_until = None
                return True, None
            return False, state.last_error or state.status.value

        return True, None

    def select_model(
        self,
        role: AgentRole,
        exclude_models: set[str] | None = None,
        require_tools: bool = False,
    ) -> RoutingDecision:
        excluded = exclude_models or set()
        policy = self.registry.get_policy(role)
        primary = policy.primary_model
        checked: list[str] = []
        unavailable_reasons: list[str] = []

        # 1. Check primary model in P
        checked.append(primary)
        if primary in excluded:
            unavailable_reasons.append(f"{primary}:excluded_this_attempt")
        else:
            ok, reason = self.is_model_available(primary, require_tools=require_tools)
            if ok:
                return RoutingDecision(
                    agent_role=role,
                    requested_primary=primary,
                    selected_model=primary,
                    pool_tier="primary",
                    candidates_checked=checked,
                )
            unavailable_reasons.append(f"{primary}:{reason}")

        primary_reason = unavailable_reasons[-1] if unavailable_reasons else "primary_unavailable"

        # 2. Fall back strictly within fallback pool F
        for fb in policy.fallback_models:
            checked.append(fb)
            if fb in excluded:
                unavailable_reasons.append(f"{fb}:excluded_this_attempt")
                continue
            # Defensive invariant check: never select a primary-pool model as fallback
            if self.registry.get_model(fb).pool != "fallback":
                unavailable_reasons.append(f"{fb}:not_in_fallback_pool")
                continue
            ok, reason = self.is_model_available(fb, require_tools=require_tools)
            if ok:
                return RoutingDecision(
                    agent_role=role,
                    requested_primary=primary,
                    selected_model=fb,
                    pool_tier="fallback",
                    fallback_reason=primary_reason,
                    candidates_checked=checked,
                )
            unavailable_reasons.append(f"{fb}:{reason}")

        raise NoEligibleModelError(
            role=role,
            attempted=checked,
            reason="; ".join(unavailable_reasons),
        )

    def record_success(
        self,
        model_id: str,
        latency_ms: float,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> float:
        state = self._health[model_id]
        state.status = ModelStatus.HEALTHY
        state.consecutive_failures = 0
        state.cooldown_until = None
        state.last_error = None
        state.total_requests += 1
        state.total_input_tokens += input_tokens
        state.total_output_tokens += output_tokens
        state.remaining_quota = max(0, state.remaining_quota - 1)
        cost = self.registry.estimate_cost_usd(model_id, input_tokens, output_tokens)
        state.total_cost_usd = round(state.total_cost_usd + cost, 6)
        if state.avg_latency_ms == 0.0:
            state.avg_latency_ms = round(latency_ms, 2)
        else:
            state.avg_latency_ms = round(state.avg_latency_ms * 0.7 + latency_ms * 0.3, 2)
        return cost

    def record_failure(
        self,
        model_id: str,
        error: str,
        is_quota_or_rate_limit: bool = False,
    ) -> None:
        state = self._health[model_id]
        state.total_requests += 1
        state.total_failures += 1
        state.consecutive_failures += 1
        state.last_error = error[:240]

        if is_quota_or_rate_limit:
            state.status = ModelStatus.QUOTA_EXHAUSTED
            state.cooldown_until = self._now() + timedelta(seconds=self.cooldown_seconds)
        elif state.consecutive_failures >= self.failure_threshold:
            state.status = ModelStatus.CIRCUIT_OPEN
            state.cooldown_until = self._now() + timedelta(seconds=self.cooldown_seconds)
        else:
            state.status = ModelStatus.DEGRADED

    def set_simulated_outage(
        self, model_id: str, down: bool, reason: str | None = None
    ) -> ModelHealthState:
        state = self._health[model_id]
        state.simulated_down = down
        state.simulated_reason = reason or ("manual_chaos_outage" if down else None)
        if down:
            state.status = ModelStatus.SIMULATED_DOWN
            state.last_error = state.simulated_reason
        else:
            state.status = ModelStatus.HEALTHY
            state.consecutive_failures = 0
            state.cooldown_until = None
            state.last_error = None
        return state

    def set_quota(self, model_id: str, remaining_quota: int) -> ModelHealthState:
        state = self._health[model_id]
        state.remaining_quota = max(0, remaining_quota)
        if state.remaining_quota == 0:
            state.status = ModelStatus.QUOTA_EXHAUSTED
            state.last_error = "quota_exhausted"
        elif not state.simulated_down and state.status == ModelStatus.QUOTA_EXHAUSTED:
            state.status = ModelStatus.HEALTHY
            state.last_error = None
        return state

    def reset_model(self, model_id: str) -> ModelHealthState:
        state = self._health[model_id]
        state.simulated_down = False
        state.simulated_reason = None
        state.status = ModelStatus.HEALTHY
        state.consecutive_failures = 0
        state.cooldown_until = None
        state.last_error = None
        if state.remaining_quota <= 0:
            state.remaining_quota = 1000
        return state

    def snapshot(self) -> dict[str, object]:
        return {
            "invariants": self.registry.verify_disjoint_pools(),
            "models": [s.model_dump(mode="json") for s in self._health.values()],
            "policies": {
                role.value: policy.model_dump(mode="json")
                for role, policy in self.registry.config.policies.items()
            },
        }

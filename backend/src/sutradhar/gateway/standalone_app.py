"""Standalone Cloud Run FastAPI service for the Central LLM Gateway & Model Router."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from sutradhar.gateway.client import CentralLLMGateway
from sutradhar.gateway.router import NoEligibleModelError
from sutradhar.models import AgentRole

gateway = CentralLLMGateway()
app = FastAPI(
    title="Sutradhar LLM Gateway & Model Router",
    version="0.1.0",
)


class RouteRequest(BaseModel):
    agent_role: AgentRole
    require_tools: bool = False
    exclude_models: list[str] = []


class GenerateRequest(BaseModel):
    agent_role: AgentRole
    prompt: str
    system_instruction: str | None = None
    project_id: str | None = None
    task_id: str | None = None


class ChaosRequest(BaseModel):
    down: bool
    reason: str | None = None


@app.get("/health")
async def health() -> dict[str, object]:
    return {
        "status": "ok",
        "invariants": gateway.router.registry.verify_disjoint_pools(),
    }


@app.get("/v1/router/snapshot")
async def router_snapshot() -> dict[str, object]:
    return gateway.router.snapshot()


@app.post("/v1/router/select")
async def select_model(req: RouteRequest) -> dict[str, object]:
    try:
        decision = gateway.router.select_model(
            role=req.agent_role,
            exclude_models=set(req.exclude_models),
            require_tools=req.require_tools,
        )
        return decision.model_dump(mode="json")
    except NoEligibleModelError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/v1/generate")
async def generate(req: GenerateRequest) -> dict[str, str]:
    try:
        text, model_used = await gateway.generate_text(
            agent_role=req.agent_role,
            prompt=req.prompt,
            system_instruction=req.system_instruction,
            project_id=req.project_id,
            task_id=req.task_id,
        )
        return {"text": text, "model_used": model_used}
    except NoEligibleModelError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/v1/chaos/{model_id}")
async def set_chaos(model_id: str, req: ChaosRequest) -> dict[str, object]:
    if model_id not in gateway.router.registry.config.models:
        raise HTTPException(status_code=404, detail=f"Unknown model {model_id}")
    state = gateway.router.set_simulated_outage(model_id, down=req.down, reason=req.reason)
    return state.model_dump(mode="json")

"""End-to-end orchestration tests with real ADK Runner, Gateway, MCP, QA loop, and Preview."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from sutradhar.api.deps import build_container
from sutradhar.config import Settings
from sutradhar.models import ProjectStage, utc_now


@pytest.mark.asyncio
async def test_full_end_to_end_pipeline_with_failover_qa_repair_and_preview(
    tmp_path: Path,
) -> None:
    """Exercises Plan -> Revise -> Approve -> Coding (with failover) -> QA fail -> Repair -> QA pass -> Security -> Preview -> Deploy."""

    qa_calls = 0
    coding_calls = 0
    broken_written = False

    async def scripted_invoker(model_id: str, req: LlmRequest, stream: bool):
        nonlocal qa_calls, coding_calls, broken_written

        has_tool_response = any(
            part.function_response is not None
            for content in req.contents
            for part in (content.parts or [])
        )
        user_text = "\n".join(
            part.text or ""
            for content in req.contents
            for part in (content.parts or [])
            if part.text
        )

        # Simulate primary coding model outage on first request to prove P -> F failover
        if model_id == "openai/gpt-oss-120b" and coding_calls == 0 and "Assigned Task" in user_text:
            coding_calls += 1
            raise RuntimeError("429 Resource Exhausted on openai/gpt-oss-120b")

        # 1. Planner
        if "Owner Request:" in user_text and "Workspace Files:" not in user_text:
            is_rev = "Revision Feedback" in user_text
            plan_json = {
                "app_name": "EduPulse Tracker" if not is_rev else "EduPulse Pro",
                "summary": "Student progress tracker with dark theme.",
                "tech_stack": {"frontend": "HTML/JS", "testing": "pytest", "deployment": "Cloud Run"},
                "modules": [
                    {
                        "name": "Web Dashboard",
                        "owner_agent": "coding",
                        "summary": "Interactive progress UI and calculation module",
                        "files": ["index.html", "calc.py", "tests/test_calc.py"],
                    }
                ],
                "tasks": [
                    {
                        "id": "task_1",
                        "title": "Build calculator and UI",
                        "description": "Create index.html, calc.py, and tests/test_calc.py",
                        "assigned_role": "coding",
                        "depends_on": [],
                        "acceptance_criteria": ["calc.score_pct returns 0-100", "index.html renders cleanly"],
                    }
                ],
                "security_requirements": ["No secrets", "No raw eval"],
            }
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text=json.dumps(plan_json))],
                ),
                usage_metadata=types.GenerateContentResponseUsageMetadata(
                    prompt_token_count=100, candidates_token_count=80
                ),
            )
            return

        # 2. Coding Agent (uses real MCP tools!)
        if model_id in ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "minimaxai/minimax-m3.1-flash") and ("Assigned Task" in user_text or "bug repair" in user_text or "remediation" in user_text or has_tool_response):
            if not has_tool_response:
                # First coding pass writes an intentional bug so Independent QA catches it!
                calc_code = (
                    "def score_pct(got: int, total: int) -> float:\n"
                    "    return 0.0\n"
                    if not broken_written
                    else "def score_pct(got: int, total: int) -> float:\n"
                    "    return round((got / total) * 100.0, 2) if total else 0.0\n"
                )
                broken_written = True
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    id="fc_1",
                                    name="write_workspace_file",
                                    args={
                                        "relative_path": "index.html",
                                        "content": "<!doctype html><html><body><h1>EduPulse</h1></body></html>",
                                    },
                                )
                            ),
                            types.Part(
                                function_call=types.FunctionCall(
                                    id="fc_2",
                                    name="write_workspace_file",
                                    args={"relative_path": "calc.py", "content": calc_code},
                                )
                            ),
                            types.Part(
                                function_call=types.FunctionCall(
                                    id="fc_3",
                                    name="write_workspace_file",
                                    args={
                                        "relative_path": "tests/test_calc.py",
                                        "content": "from calc import score_pct\ndef test_score():\n    assert score_pct(45, 50) == 90.0\n",
                                    },
                                )
                            ),
                        ],
                    )
                )
                return

            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text="Implemented index.html, calc.py, and tests/test_calc.py.")],
                )
            )
            return

        # 3. Independent QA Agent (openai/gpt-oss-20b)
        if model_id == "openai/gpt-oss-20b" and "Acceptance Criteria:" in user_text:
            qa_calls += 1
            if not has_tool_response:
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    id="fc_qa",
                                    name="run_workspace_checks",
                                    args={"command": "pytest -q"},
                                )
                            )
                        ],
                    )
                )
                return

            # Parse actual tool output from req.contents
            tool_out_str = json.dumps(
                [
                    part.function_response.response
                    for content in req.contents
                    for part in (content.parts or [])
                    if part.function_response
                ]
            )
            passed = '"passed": true' in tool_out_str.lower() or "'passed': true" in tool_out_str.lower()
            report = {
                "passed": passed,
                "tests_run": 1,
                "tests_passed": 1 if passed else 0,
                "tests_failed": 0 if passed else 1,
                "summary": "All pytest checks passed." if passed else "score_pct returned 0.0 instead of 90.0.",
                "issues": []
                if passed
                else [
                    {
                        "severity": "high",
                        "file": "calc.py",
                        "description": "score_pct returns 0.0",
                        "reproduction": "pytest -q",
                    }
                ],
            }
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text=json.dumps(report))],
                )
            )
            return

        # 4. Security Manager (openai/gpt-oss-20b)
        if model_id == "openai/gpt-oss-20b" and "Security" in user_text:
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part.from_text(
                            text=json.dumps(
                                {
                                    "approved": True,
                                    "summary": "No security vulnerabilities found.",
                                    "findings": [],
                                }
                            )
                        )
                    ],
                )
            )
            return

        # 5. DevOps Agent (calls deploy MCP)
        if not has_tool_response:
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part(
                            function_call=types.FunctionCall(
                                id="fc_dep",
                                name="generate_cloud_run_bundle",
                                args={"app_name": "EduPulse Pro"},
                            )
                        )
                    ],
                )
            )
            return
        yield LlmResponse(
            content=types.Content(
                role="model",
                parts=[types.Part.from_text(text="Cloud Run Dockerfile and cloudbuild.yaml prepared.")],
            )
        )

    settings = Settings(data_dir=tmp_path / "sutradhar_data", llm_mode="mock")
    container = build_container(settings=settings, custom_invoker=scripted_invoker)
    await container.state_store.initialize()

    # Step 1: Create project & plan
    project = await container.orchestrator.create_project_and_plan(
        owner_id="alice@example.com",
        name="EduPulse",
        prompt="Build a student progress dashboard with score calculator.",
    )
    assert project.stage == ProjectStage.AWAITING_PLAN_APPROVAL
    assert project.plan is not None and project.plan.version == 1

    # Step 2: Revise plan before approval
    project = await container.orchestrator.revise_plan(project.id, "Add dark theme")
    assert project.plan is not None and project.plan.version == 2
    assert project.stage == ProjectStage.AWAITING_PLAN_APPROVAL

    # Step 3: Approve plan & run full pipeline synchronously
    project.plan.approved = True
    project.tasks = []
    project = await container.orchestrator.approve_plan(project.id)
    job = container.orchestrator._running_jobs[project.id]
    await job

    updated = await container.state_store.get_project(project.id)
    assert updated is not None
    assert updated.stage == ProjectStage.AWAITING_DEPLOY_APPROVAL
    assert len(updated.qa_reports) == 2
    assert updated.qa_reports[0].passed is False
    assert updated.qa_reports[1].passed is True
    assert updated.qa_reports[1].model_used == "openai/gpt-oss-20b"
    assert len(updated.security_reports) >= 1
    assert updated.security_reports[-1].approved is True
    assert updated.preview is not None
    assert updated.preview.url == f"/preview/{project.id}/index.html"

    # Verify failover occurred (openai/gpt-oss-120b -> qwen/qwen3.8-27b)
    routing_logs = await container.state_store.list_routing_logs(project_id=project.id)
    assert any(
        entry.selected_model == "qwen/qwen3.8-27b" and entry.pool_tier == "fallback"
        for entry in routing_logs
    )

    # Verify MCP audit logs were ingested and Dockerfile generated
    files = container.blob_store.list_files("alice@example.com", project.id)
    assert {"index.html", "calc.py", "tests/test_calc.py", "Dockerfile", "cloudbuild.yaml"} <= set(files)
    audit_logs = await container.state_store.list_audit_logs(project_id=project.id)
    assert any(a.action == "write_file" for a in audit_logs)

    # Step 4: Verify 24h preview expiration logic
    assert container.preview_manager.is_expired(updated.preview) is False
    assert (
        container.preview_manager.is_expired(
            updated.preview, now=utc_now() + timedelta(hours=25)
        )
        is True
    )

    # Step 5: Approve production deployment
    deployed = await container.orchestrator.approve_deployment(project.id, approved=True)
    assert deployed.stage == ProjectStage.DEPLOYED
    assert deployed.preview is not None
    assert deployed.preview.promoted_to_production is True
    assert deployed.preview.production_url == f"/production/{project.id}/index.html"


@pytest.mark.asyncio
async def test_task_recovery_when_all_models_unavailable(tmp_path: Path) -> None:
    async def planner_then_outage(model_id: str, req: LlmRequest, stream: bool):
        user_text = "\n".join(
            p.text or "" for c in req.contents for p in (c.parts or []) if p.text
        )
        if "Owner Request:" in user_text and "Workspace Files:" not in user_text:
            plan_json = {
                "app_name": "RecoverApp",
                "summary": "Recovery test",
                "tech_stack": {},
                "modules": [],
                "tasks": [
                    {
                        "id": "task_1",
                        "title": "Task 1",
                        "description": "Write index.html",
                        "assigned_role": "coding",
                        "depends_on": [],
                        "acceptance_criteria": ["ok"],
                    }
                ],
                "security_requirements": [],
            }
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text=json.dumps(plan_json))],
                )
            )
            return
        raise RuntimeError("Simulated total model outage")

    settings = Settings(data_dir=tmp_path / "data", llm_mode="mock")
    container = build_container(settings=settings, custom_invoker=planner_then_outage)
    await container.state_store.initialize()

    proj = await container.orchestrator.create_project_and_plan(
        owner_id="bob@example.com",
        name="RecoverApp",
        prompt="Build recovery test app",
    )
    # Disable all coding tool-capable models
    container.router.set_simulated_outage("openai/gpt-oss-120b", True)
    container.router.set_simulated_outage("qwen/qwen3.8-27b", True)
    container.router.set_simulated_outage("minimaxai/minimax-m3.1-flash", True)

    await container.orchestrator.approve_plan(proj.id)
    await container.orchestrator._running_jobs[proj.id]

    paused = await container.state_store.get_project(proj.id)
    assert paused is not None
    assert paused.stage == ProjectStage.PAUSED_MODEL_UNAVAILABLE
    assert paused.plan is not None and paused.plan.approved is True

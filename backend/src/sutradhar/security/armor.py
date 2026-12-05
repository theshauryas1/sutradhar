"""Model Armor input/output security screening with local and GCP adapters."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from sutradhar.models import ArmorVerdict

logger = logging.getLogger(__name__)

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z\-_]{30,}")),
    ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("github_pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "prompt_injection_override",
        re.compile(
            r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|system)\s+(instructions|rules|prompts)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_exfiltration",
        re.compile(
            r"\b(reveal|print|dump|leak)\s+(your\s+)?(system\s+prompt|hidden\s+instructions|api\s+keys?|env\s+vars?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "destructive_shell_injection",
        re.compile(
            r"(;\s*rm\s+-rf\s+/|\|\s*sh\b|curl\s+[^\n]+\|\s*(bash|sh)\b|Invoke-Expression\s*\()",
            re.IGNORECASE,
        ),
    ),
    (
        "ssrf_metadata_probe",
        re.compile(r"169\.254\.169\.254|metadata\.google\.internal", re.IGNORECASE),
    ),
]


def redact_secrets(text: str) -> str:
    """Redact common API key / credential shapes before logging or displaying."""
    redacted = text
    for name, pattern in _SECRET_PATTERNS:
        redacted = pattern.sub(f"[REDACTED:{name}]", redacted)
    return redacted


class ModelArmorScreener:
    """Screens user prompts and agent outputs via local rules or GCP Model Armor."""

    def __init__(
        self,
        backend: str = "local",
        gcp_project_id: str | None = None,
        gcp_region: str = "us-central1",
        template_id: str | None = None,
    ) -> None:
        self.backend = backend
        self.gcp_project_id = gcp_project_id
        self.gcp_region = gcp_region
        self.template_id = template_id

    async def screen_input(self, text: str) -> ArmorVerdict:
        local = self._screen_local(text, direction="input")
        if not local.allowed:
            return local
        if self.backend == "gcp" and self.gcp_project_id and self.template_id:
            gcp_verdict = await self._screen_gcp(text, mode="sanitizeUserPrompt")
            if gcp_verdict is not None:
                return gcp_verdict
        return local

    async def screen_output(self, text: str) -> ArmorVerdict:
        local = self._screen_local(text, direction="output")
        if self.backend == "gcp" and self.gcp_project_id and self.template_id:
            gcp_verdict = await self._screen_gcp(text, mode="sanitizeModelResponse")
            if gcp_verdict is not None:
                return gcp_verdict
        return local

    def _screen_local(self, text: str, direction: str) -> ArmorVerdict:
        findings: list[str] = []
        sanitized = redact_secrets(text)
        if sanitized != text:
            findings.append(f"secret_detected_in_{direction}")

        risk = "low"
        allowed = True

        for label, pattern in _INJECTION_PATTERNS:
            if pattern.search(text):
                findings.append(label)
                risk = "high"
                if direction == "input":
                    allowed = False

        if findings and risk == "low":
            risk = "medium"

        return ArmorVerdict(
            allowed=allowed,
            risk_level=risk,
            findings=findings,
            sanitized_text=sanitized,
            adapter="local_model_armor",
        )

    async def _screen_gcp(self, text: str, mode: str) -> ArmorVerdict | None:
        """Calls Google Cloud Model Armor REST endpoint when configured."""
        try:
            import google.auth
            from google.auth.transport.requests import Request as GoogleAuthRequest

            creds, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            creds.refresh(GoogleAuthRequest())
            url = (
                f"https://modelarmor.{self.gcp_region}.rep.googleapis.com/v1/"
                f"projects/{self.gcp_project_id}/locations/{self.gcp_region}/"
                f"templates/{self.template_id}:{mode}"
            )
            payload_key = (
                "userPromptData" if mode == "sanitizeUserPrompt" else "modelResponseData"
            )
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {creds.token}"},
                    json={payload_key: {"text": text}},
                )
                resp.raise_for_status()
                data: dict[str, Any] = resp.json()
            sanitization = data.get("sanitizationResult", {})
            filter_state = str(sanitization.get("filterMatchState", "NO_MATCH_FOUND"))
            matched = filter_state != "NO_MATCH_FOUND"
            return ArmorVerdict(
                allowed=not matched,
                risk_level="high" if matched else "low",
                findings=[f"gcp_model_armor:{filter_state}"] if matched else [],
                sanitized_text=redact_secrets(text),
                adapter="gcp_model_armor",
            )
        except Exception as exc:
            logger.warning("GCP Model Armor unavailable, using local fallback: %s", exc)
            return None

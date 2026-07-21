"""Strict, privacy-safe, append-only telemetry for AI classification runs."""

from __future__ import annotations

import os
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from modules.mapping import CLIENT_ID_PATTERN


TELEMETRY_DIRECTORY = Path("database/telemetry")
FallbackReason = Literal[
    "missing_api_key",
    "initialization_error",
    "timeout",
    "rate_limit",
    "transport_error",
    "server_error",
    "request_error",
    "structured_output_invalid",
    "validation_failed",
    "refusal",
    "incomplete_response",
    "simulation_disabled",
    "local_preparation_error",
]


class _StrictTelemetryModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AIClassificationRunContext(_StrictTelemetryModel):
    """The non-sensitive fields fixed at the beginning of one AI run."""

    run_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    client_id: str
    engagement_key: str | None
    total_transactions: int = Field(ge=0)
    deterministic_rule_count: int = Field(ge=0)
    client_memory_count: int = Field(ge=0)
    global_mapping_count: int = Field(ge=0)
    keyword_rule_count: int = Field(ge=0)
    unresolved_before_ai_count: int = Field(ge=0)
    ai_requested_count: int = Field(ge=0)
    human_review_count: int = Field(ge=0)
    cache_hit_count: int | None = Field(default=None, ge=0)
    cache_miss_count: int | None = Field(default=None, ge=0)
    model_name: str

    @field_validator("client_id")
    @classmethod
    def validate_client_id(cls, value: str) -> str:
        if not CLIENT_ID_PATTERN.fullmatch(value):
            raise ValueError("client_id does not meet the application contract")
        return value

    @model_validator(mode="after")
    def validate_deterministic_counts(self) -> "AIClassificationRunContext":
        expected = (
            self.client_memory_count
            + self.global_mapping_count
            + self.keyword_rule_count
        )
        if self.deterministic_rule_count != expected:
            raise ValueError("deterministic_rule_count must equal its component counts")
        if self.ai_requested_count > self.unresolved_before_ai_count:
            raise ValueError("ai_requested_count cannot exceed unresolved_before_ai_count")
        return self


class AIClassificationTelemetry(AIClassificationRunContext):
    """One validated terminal JSONL record for one AI classification run."""

    ai_validated_count: int = Field(ge=0)
    ai_failed_validation_count: int = Field(ge=0)
    ai_omitted_count: int = Field(ge=0)
    api_call_count: int = Field(ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    estimated_api_cost: float | None = Field(default=None, ge=0)
    api_status: str
    fallback_reason: FallbackReason | None = None
    duration_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_terminal_counts(self) -> "AIClassificationTelemetry":
        classified_count = (
            self.ai_validated_count
            + self.ai_failed_validation_count
            + self.ai_omitted_count
        )
        if classified_count != self.ai_requested_count:
            raise ValueError(
                "validated + failed + omitted must equal ai_requested_count"
            )
        if (self.fallback_reason is None) != (self.api_status == "completed"):
            raise ValueError(
                "completed runs require no fallback reason; failed runs require one"
            )
        return self


@dataclass
class TelemetryRun:
    """In-memory context that can produce exactly one terminal record."""

    context: AIClassificationRunContext
    started_at: float
    finalized: bool = False


def configured_model_name(default_model: str) -> str:
    """Return the configured model name without recording credentials."""
    return os.getenv("OPENAI_MODEL") or default_model


def start_ai_run(
    transactions: pd.DataFrame,
    *,
    client_id: str,
    engagement_key: str | None,
    unresolved_before_ai_count: int,
    ai_requested_count: int,
    model_name: str,
) -> TelemetryRun:
    """Start one run using counts only; transaction content is never retained."""
    rules = transactions.get("Rule Applied", pd.Series("", index=transactions.index))
    rule_counts = rules.fillna("").astype(str).str.strip()
    client_memory_count = int((rule_counts == "Client Mapping").sum())
    global_mapping_count = int((rule_counts == "Global Mapping").sum())
    keyword_rule_count = int((rule_counts == "Yes").sum())
    context = AIClassificationRunContext(
        client_id=client_id,
        engagement_key=engagement_key,
        total_transactions=len(transactions),
        deterministic_rule_count=(
            client_memory_count + global_mapping_count + keyword_rule_count
        ),
        client_memory_count=client_memory_count,
        global_mapping_count=global_mapping_count,
        keyword_rule_count=keyword_rule_count,
        unresolved_before_ai_count=unresolved_before_ai_count,
        ai_requested_count=ai_requested_count,
        human_review_count=unresolved_before_ai_count,
        model_name=model_name,
    )
    return TelemetryRun(context=context, started_at=time.monotonic())


def finish_ai_run(
    run: TelemetryRun,
    *,
    ai_validated_count: int,
    ai_failed_validation_count: int,
    ai_omitted_count: int,
    api_call_count: int,
    input_tokens: int | None,
    output_tokens: int | None,
    api_status: str,
    fallback_reason: FallbackReason | None,
    directory: Path = TELEMETRY_DIRECTORY,
) -> AIClassificationTelemetry:
    """Validate and append the one allowed terminal event for a run."""
    if run.finalized:
        raise ValueError("Telemetry run already has a terminal record")
    record = AIClassificationTelemetry(
        **run.context.model_dump(),
        ai_validated_count=ai_validated_count,
        ai_failed_validation_count=ai_failed_validation_count,
        ai_omitted_count=ai_omitted_count,
        api_call_count=api_call_count,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_api_cost=_estimated_cost(input_tokens, output_tokens),
        api_status=api_status,
        fallback_reason=fallback_reason,
        duration_ms=round((time.monotonic() - run.started_at) * 1000),
    )
    _append_jsonl(record, directory)
    run.finalized = True
    return record


def telemetry_path(client_id: str, directory: Path = TELEMETRY_DIRECTORY) -> Path:
    """Return the collision-free per-client path after contract validation."""
    AIClassificationRunContext.model_validate(
        {
            "client_id": client_id,
            "engagement_key": None,
            "total_transactions": 0,
            "deterministic_rule_count": 0,
            "client_memory_count": 0,
            "global_mapping_count": 0,
            "keyword_rule_count": 0,
            "unresolved_before_ai_count": 0,
            "ai_requested_count": 0,
            "human_review_count": 0,
            "model_name": "path-validation",
        }
    )
    return directory / f"{client_id}.jsonl"


def _estimated_cost(input_tokens: int | None, output_tokens: int | None) -> float | None:
    """Calculate cost only when both explicit local rates and token counts exist."""
    if input_tokens is None or output_tokens is None:
        return None
    try:
        input_rate = float(os.environ["LUCKY_COOKIE_INPUT_COST_PER_1K"])
        output_rate = float(os.environ["LUCKY_COOKIE_OUTPUT_COST_PER_1K"])
        input_cost = input_tokens / 1000 * input_rate
        output_cost = output_tokens / 1000 * output_rate
        return round(input_cost + output_cost, 8)
    except (KeyError, ValueError):
        return None


def _append_jsonl(record: AIClassificationTelemetry, directory: Path) -> None:
    """Append only validated, schema-defined fields to the client-local JSONL file."""
    directory.mkdir(parents=True, exist_ok=True)
    with telemetry_path(record.client_id, directory).open("a", encoding="utf-8") as file:
        file.write(record.model_dump_json() + "\n")

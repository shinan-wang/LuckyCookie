"""Transport boundary for OpenAI transaction-classification requests."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import pandas as pd
from pydantic import ValidationError

from modules.ai_review import (
    ClassificationProposal,
    bind_proposal_snapshots,
    build_classification_input,
    create_classification_response_model,
    validate_classification_response,
)

DEFAULT_OPENAI_MODEL = "gpt-5.6"


class OpenAIClassificationError(RuntimeError):
    """A recoverable failure that must leave transactions unchanged."""

    def __init__(
        self,
        message: str,
        *,
        reason: str = "request_error",
        api_status: str = "unavailable",
        api_call_count: int = 0,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        failed_validation_count: int = 0,
        omitted_count: int = 0,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.api_status = api_status
        self.api_call_count = api_call_count
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.failed_validation_count = failed_validation_count
        self.omitted_count = omitted_count


@dataclass(frozen=True)
class ClassificationRunResult:
    """Validated proposals and non-sensitive API metadata for telemetry."""

    proposals: list[ClassificationProposal]
    model_name: str
    input_tokens: int | None
    output_tokens: int | None


def _refusal_text(response: Any) -> str | None:
    for output in getattr(response, "output", []) or []:
        if getattr(output, "type", None) != "message":
            continue
        for item in getattr(output, "content", []) or []:
            if getattr(item, "type", None) == "refusal":
                return str(getattr(item, "refusal", "Request refused."))
    return None


def _usage_tokens(response: Any) -> tuple[int | None, int | None]:
    usage = getattr(response, "usage", None)
    return (
        getattr(usage, "input_tokens", None),
        getattr(usage, "output_tokens", None),
    )


def _transport_reason(error: Exception) -> str:
    detail = f"{type(error).__name__} {error}".lower()
    if "timeout" in detail:
        return "timeout"
    if "rate" in detail and "limit" in detail:
        return "rate_limit"
    if "connection" in detail or "network" in detail or "transport" in detail:
        return "transport_error"
    if "server" in detail or "internal" in detail:
        return "server_error"
    return "request_error"


def _development_failure(simulation: str | None, requested_count: int) -> None:
    if simulation is None or simulation == "none":
        return
    if os.getenv("LUCKY_COOKIE_DEV_MODE", "").lower() != "true":
        raise OpenAIClassificationError(
            "Development failure simulation is disabled.",
            reason="simulation_disabled",
            failed_validation_count=requested_count,
        )
    failures = {
        "missing_api_key": "missing_api_key",
        "timeout": "timeout",
        "malformed_structured_output": "structured_output_invalid",
        "unsupported_wtb_code": "validation_failed",
    }
    if simulation not in failures:
        raise OpenAIClassificationError("Unknown development failure simulation.")
    reason = failures[simulation]
    raise OpenAIClassificationError(
        "Simulated AI classification failure.",
        reason=reason,
        api_status="simulated_failure",
        api_call_count=0,
        failed_validation_count=requested_count,
    )


def classify_unresolved_transactions(
    unresolved: pd.DataFrame,
    *,
    client_setup: dict[str, Any],
    wtb_master: pd.DataFrame,
    transaction_types: list[str],
    vat_options: list[str],
    api_key: str | None = None,
    model: str | None = None,
    client: Any | None = None,
    development_simulation: str | None = None,
) -> list[ClassificationProposal]:
    """Request and validate structured proposals for an unresolved batch."""
    return run_unresolved_classification(
        unresolved,
        client_setup=client_setup,
        wtb_master=wtb_master,
        transaction_types=transaction_types,
        vat_options=vat_options,
        api_key=api_key,
        model=model,
        client=client,
        development_simulation=development_simulation,
    ).proposals


def run_unresolved_classification(
    unresolved: pd.DataFrame,
    *,
    client_setup: dict[str, Any],
    wtb_master: pd.DataFrame,
    transaction_types: list[str],
    vat_options: list[str],
    api_key: str | None = None,
    model: str | None = None,
    client: Any | None = None,
    development_simulation: str | None = None,
) -> ClassificationRunResult:
    """Run the transport boundary and expose metadata without raw model output."""
    if unresolved.empty:
        return ClassificationRunResult([], model or DEFAULT_OPENAI_MODEL, None, None)

    try:
        _development_failure(development_simulation, len(unresolved))
        active_codes = wtb_master.loc[wtb_master["Active"] == "Yes", "Code"].tolist()
        response_model = create_classification_response_model(
            active_codes,
            transaction_types,
            vat_options,
        )
        input_messages = build_classification_input(
            unresolved,
            client_setup,
            wtb_master,
            transaction_types,
            vat_options,
        )
    except OpenAIClassificationError:
        raise
    except Exception as error:
        raise OpenAIClassificationError(
            "AI classification preparation failed.",
            reason="local_preparation_error",
            api_status="local_failure",
            failed_validation_count=len(unresolved),
        ) from error

    if client is None:
        resolved_key = api_key or os.getenv("OPENAI_API_KEY")
        if not resolved_key:
            raise OpenAIClassificationError(
                "OpenAI is not configured. Set OPENAI_API_KEY to use AI classification.",
                reason="missing_api_key",
                failed_validation_count=len(unresolved),
            )
        try:
            from openai import OpenAI

            client = OpenAI(api_key=resolved_key, timeout=30.0, max_retries=2)
        except Exception as error:
            raise OpenAIClassificationError(
                "Could not initialize OpenAI.",
                reason="initialization_error",
                failed_validation_count=len(unresolved),
            ) from error

    resolved_model = model or os.getenv("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL
    try:
        parse_arguments: dict[str, Any] = {
            "model": resolved_model,
            "input": input_messages,
            "text_format": response_model,
            "store": False,
        }
        response = client.responses.parse(**parse_arguments)
    except Exception as error:
        is_structured_output_error = isinstance(error, ValidationError)
        raise OpenAIClassificationError(
            f"OpenAI request failed: {error}",
            reason=(
                "structured_output_invalid"
                if is_structured_output_error
                else _transport_reason(error)
            ),
            api_status=("validation_failed" if is_structured_output_error else "request_failed"),
            api_call_count=1,
            failed_validation_count=len(unresolved),
        ) from error

    input_tokens, output_tokens = _usage_tokens(response)
    refusal = _refusal_text(response)
    if refusal:
        raise OpenAIClassificationError(
            "OpenAI declined the classification request.",
            reason="refusal",
            api_status="refused",
            api_call_count=1,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            failed_validation_count=len(unresolved),
        )
    if getattr(response, "status", None) != "completed":
        raise OpenAIClassificationError(
            "OpenAI returned an incomplete response.",
            reason="incomplete_response",
            api_status="incomplete",
            api_call_count=1,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            failed_validation_count=len(unresolved),
        )

    parsed = getattr(response, "output_parsed", None)
    if parsed is None:
        raise OpenAIClassificationError(
            "OpenAI returned no parsed classification data.",
            reason="structured_output_invalid",
            api_status="validation_failed",
            api_call_count=1,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            failed_validation_count=len(unresolved),
        )

    try:
        proposals = validate_classification_response(
            parsed,
            unresolved["Transaction ID"].astype(str).tolist(),
            set(active_codes),
            set(transaction_types),
            set(vat_options),
        )
    except ValueError as error:
        raw_items = getattr(parsed, "classifications", [])
        submitted_ids = set(unresolved["Transaction ID"].astype(str))
        returned_ids = [str(getattr(item, "transaction_id", "")) for item in raw_items]
        returned_known_ids = submitted_ids.intersection(returned_ids)
        omitted_count = len(submitted_ids - returned_known_ids)
        raise OpenAIClassificationError(
            f"OpenAI classification failed local validation: {error}",
            reason="validation_failed",
            api_status="validation_failed",
            api_call_count=1,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            failed_validation_count=len(returned_known_ids),
            omitted_count=omitted_count,
        ) from error
    bound_proposals = bind_proposal_snapshots(
        proposals,
        unresolved,
        client_setup=client_setup,
        transaction_types=transaction_types,
        vat_options=vat_options,
        wtb_master=wtb_master,
    )
    return ClassificationRunResult(
        bound_proposals, resolved_model, input_tokens, output_tokens
    )

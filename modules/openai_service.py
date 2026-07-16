"""Transport boundary for OpenAI transaction-classification requests."""

from __future__ import annotations

import os
from typing import Any

import pandas as pd

from modules.ai_review import (
    ClassificationProposal,
    build_classification_input,
    create_classification_response_model,
    validate_classification_response,
)

DEFAULT_OPENAI_MODEL = "gpt-5.6"


class OpenAIClassificationError(RuntimeError):
    """A recoverable failure that must leave transactions unchanged."""


def _refusal_text(response: Any) -> str | None:
    for output in getattr(response, "output", []) or []:
        if getattr(output, "type", None) != "message":
            continue
        for item in getattr(output, "content", []) or []:
            if getattr(item, "type", None) == "refusal":
                return str(getattr(item, "refusal", "Request refused."))
    return None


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
) -> list[ClassificationProposal]:
    """Request and validate structured proposals for an unresolved batch."""
    if unresolved.empty:
        return []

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

    if client is None:
        resolved_key = api_key or os.getenv("OPENAI_API_KEY")
        if not resolved_key:
            raise OpenAIClassificationError(
                "OpenAI is not configured. Set OPENAI_API_KEY to use AI classification."
            )
        try:
            from openai import OpenAI

            client = OpenAI(api_key=resolved_key, timeout=30.0, max_retries=2)
        except Exception as error:
            raise OpenAIClassificationError(
                f"Could not initialize OpenAI: {error}"
            ) from error

    try:
        parse_arguments: dict[str, Any] = {
            "model": model or os.getenv("OPENAI_MODEL", DEFAULT_OPENAI_MODEL),
            "input": input_messages,
            "text_format": response_model,
            "store": False,
        }
        response = client.responses.parse(**parse_arguments)
    except Exception as error:
        raise OpenAIClassificationError(f"OpenAI request failed: {error}") from error

    refusal = _refusal_text(response)
    if refusal:
        raise OpenAIClassificationError(f"OpenAI declined the request: {refusal}")
    if getattr(response, "status", None) != "completed":
        reason = getattr(getattr(response, "incomplete_details", None), "reason", None)
        raise OpenAIClassificationError(
            f"OpenAI returned an incomplete response{f': {reason}' if reason else ''}."
        )

    parsed = getattr(response, "output_parsed", None)
    if parsed is None:
        raise OpenAIClassificationError("OpenAI returned no parsed classification data.")

    try:
        return validate_classification_response(
            parsed,
            unresolved["Transaction ID"].astype(str).tolist(),
            set(active_codes),
            set(transaction_types),
            set(vat_options),
        )
    except ValueError as error:
        raise OpenAIClassificationError(
            f"OpenAI classification failed local validation: {error}"
        ) from error

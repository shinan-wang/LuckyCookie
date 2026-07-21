"""Tests for strict, sanitized local AI funnel telemetry."""

import json

import pytest
from pydantic import ValidationError

from modules.ai_telemetry import (
    AIClassificationTelemetry,
    finish_ai_run,
    start_ai_run,
    telemetry_path,
)
from tests.helpers import make_transactions


def make_run(app_module):
    transactions = make_transactions(
        app_module,
        [("Private vendor description", -10.0, "Suspense")],
    )
    return start_ai_run(
        transactions,
        client_id="acme_ltd",
        engagement_key="engagement-1",
        unresolved_before_ai_count=1,
        ai_requested_count=1,
        model_name="test-model",
    )


def finish_success(run, directory):
    return finish_ai_run(
        run,
        directory=directory,
        ai_validated_count=1,
        ai_failed_validation_count=0,
        ai_omitted_count=0,
        api_call_count=1,
        input_tokens=None,
        output_tokens=None,
        api_status="completed",
        fallback_reason=None,
    )


def test_telemetry_is_append_only_and_excludes_transaction_content(tmp_path, app_module):
    record = finish_success(make_run(app_module), tmp_path)

    lines = (tmp_path / "acme_ltd.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == record.model_dump(mode="json")
    assert "Private vendor description" not in lines[0]
    assert "prompt" not in json.loads(lines[0])
    assert "response" not in json.loads(lines[0])


def test_telemetry_rejects_sensitive_and_unknown_fields(app_module):
    run = make_run(app_module)
    payload = {
        **run.context.model_dump(),
        "ai_validated_count": 1,
        "ai_failed_validation_count": 0,
        "ai_omitted_count": 0,
        "api_call_count": 1,
        "input_tokens": None,
        "output_tokens": None,
        "estimated_api_cost": None,
        "api_status": "completed",
        "fallback_reason": None,
        "duration_ms": 1,
        "raw_prompt": "sensitive",
    }
    with pytest.raises(ValidationError):
        AIClassificationTelemetry.model_validate(payload)


def test_telemetry_enforces_count_invariants(app_module):
    run = make_run(app_module)
    payload = {
        **run.context.model_dump(),
        "ai_validated_count": 1,
        "ai_failed_validation_count": 1,
        "ai_omitted_count": 0,
        "api_call_count": 1,
        "input_tokens": None,
        "output_tokens": None,
        "estimated_api_cost": None,
        "api_status": "validation_failed",
        "fallback_reason": "validation_failed",
        "duration_ms": 1,
    }
    with pytest.raises(ValidationError, match=r"validated \+ failed \+ omitted"):
        AIClassificationTelemetry.model_validate(payload)


def test_telemetry_paths_are_client_isolated_and_reject_collisions(tmp_path):
    first = telemetry_path("client_one", tmp_path)
    second = telemetry_path("client-one", tmp_path)
    assert first != second
    with pytest.raises(ValidationError):
        telemetry_path("client/one", tmp_path)


def test_telemetry_run_ids_and_terminal_records_are_unique(tmp_path, app_module):
    first = make_run(app_module)
    second = make_run(app_module)
    assert first.context.run_id != second.context.run_id

    finish_success(first, tmp_path)
    with pytest.raises(ValueError, match="terminal record"):
        finish_success(first, tmp_path)


def test_explicit_cost_configuration_is_required(tmp_path, app_module, monkeypatch):
    record = finish_ai_run(
        make_run(app_module),
        directory=tmp_path,
        ai_validated_count=1,
        ai_failed_validation_count=0,
        ai_omitted_count=0,
        api_call_count=1,
        input_tokens=1000,
        output_tokens=500,
        api_status="completed",
        fallback_reason=None,
    )
    assert record.estimated_api_cost is None

    monkeypatch.setenv("LUCKY_COOKIE_INPUT_COST_PER_1K", "0.01")
    monkeypatch.setenv("LUCKY_COOKIE_OUTPUT_COST_PER_1K", "0.02")
    record = finish_ai_run(
        make_run(app_module),
        directory=tmp_path,
        ai_validated_count=1,
        ai_failed_validation_count=0,
        ai_omitted_count=0,
        api_call_count=1,
        input_tokens=1000,
        output_tokens=500,
        api_status="completed",
        fallback_reason=None,
    )
    assert record.estimated_api_cost == 0.02

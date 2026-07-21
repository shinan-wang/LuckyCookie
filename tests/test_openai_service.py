"""Tests for the isolated OpenAI Responses API boundary."""

from types import SimpleNamespace
from typing import Any

import pytest

from modules.openai_service import (
    OpenAIClassificationError,
    classify_unresolved_transactions,
    run_unresolved_classification,
)
from tests.helpers import CLIENT_SETUP, make_transactions


def active_non_suspense_account(wtb_master):
    return wtb_master[
        (wtb_master["Active"] == "Yes")
        & (wtb_master["Account Name"] != "Suspense")
    ].iloc[0]


class FakeResponses:
    def __init__(self, account, vat_rate="23%"):
        self.account = account
        self.vat_rate = vat_rate
        self.kwargs: dict[str, Any] | None = None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        response_model = kwargs["text_format"]
        parsed = response_model.model_validate(
            {
                "schema_version": "1",
                "classifications": [
                    {
                        "transaction_id": "TX000001",
                        "status": "suggested",
                        "suggested_wtb_code": self.account["Code"],
                        "suggested_transaction_type": "Expense",
                        "suggested_vat_rate": self.vat_rate,
                        "confidence": "high",
                        "reason": "Description indicates an expense",
                    }
                ],
            }
        )
        return SimpleNamespace(
            status="completed",
            output_parsed=parsed,
            output=[],
            incomplete_details=None,
            usage=SimpleNamespace(input_tokens=12, output_tokens=7),
        )


class PayloadResponses:
    """Mock a model response by running its payload through the strict SDK schema."""

    def __init__(self, payload):
        self.payload = payload

    def parse(self, **kwargs):
        parsed = kwargs["text_format"].model_validate(self.payload)
        return SimpleNamespace(
            status="completed",
            output_parsed=parsed,
            output=[],
            incomplete_details=None,
            usage=SimpleNamespace(input_tokens=4, output_tokens=2),
        )


class UnparseableResponses:
    def parse(self, **kwargs):
        return SimpleNamespace(
            status="completed",
            output_parsed=None,
            output=[],
            incomplete_details=None,
            usage=SimpleNamespace(input_tokens=4, output_tokens=2),
        )


class ResponseStateResponses:
    def __init__(self, response):
        self.response = response

    def parse(self, **kwargs):
        return self.response


def test_calls_responses_parse_with_structured_output(app_module, wtb_master):
    account = active_non_suspense_account(wtb_master)
    unresolved = make_transactions(app_module, [("Unknown vendor", -50.0, "Suspense")])
    fake_responses = FakeResponses(account)
    fake_client = SimpleNamespace(responses=fake_responses)

    proposals = classify_unresolved_transactions(
        unresolved,
        client_setup=CLIENT_SETUP,
        wtb_master=wtb_master,
        transaction_types=["Expense"],
        vat_options=["No VAT", "23%"],
        client=fake_client,
        model="test-model",
    )

    assert proposals[0].suggested_vat_rate == "23%"
    assert fake_responses.kwargs is not None
    assert fake_responses.kwargs["model"] == "test-model"
    assert fake_responses.kwargs["store"] is False
    assert fake_responses.kwargs["input"][0]["role"] == "system"


def test_run_result_exposes_tokens_without_raw_response(app_module, wtb_master):
    account = active_non_suspense_account(wtb_master)
    unresolved = make_transactions(app_module, [("Unknown vendor", -50.0, "Suspense")])
    result = run_unresolved_classification(
        unresolved,
        client_setup=CLIENT_SETUP,
        wtb_master=wtb_master,
        transaction_types=["Expense"],
        vat_options=["No VAT", "23%"],
        client=SimpleNamespace(responses=FakeResponses(account)),
        model="test-model",
    )
    assert result.model_name == "test-model"
    assert (result.input_tokens, result.output_tokens) == (12, 7)


@pytest.mark.parametrize(
    "case",
    [
        "missing_required_field",
        "unexpected_extra_field",
        "unsupported_wtb_code",
        "unsupported_vat_rate",
        "invalid_confidence",
        "invalid_transaction_type",
    ],
)
def test_invalid_mocked_structured_output_leaves_transactions_unchanged(
    app_module, wtb_master, case
):
    account = active_non_suspense_account(wtb_master)
    unresolved = make_transactions(app_module, [("Unknown vendor", -50.0, "Suspense")])
    original = unresolved.copy(deep=True)
    item = {
        "transaction_id": "TX000001",
        "status": "suggested",
        "suggested_wtb_code": account["Code"],
        "suggested_transaction_type": "Expense",
        "suggested_vat_rate": "No VAT",
        "confidence": "high",
        "reason": "Model mock",
    }
    mutations = {
        "missing_required_field": lambda: item.pop("reason"),
        "unexpected_extra_field": lambda: item.update({"unexpected": "no"}),
        "unsupported_wtb_code": lambda: item.update({"suggested_wtb_code": "BAD"}),
        "unsupported_vat_rate": lambda: item.update({"suggested_vat_rate": "17%"}),
        "invalid_confidence": lambda: item.update({"confidence": "certain"}),
        "invalid_transaction_type": lambda: item.update({"suggested_transaction_type": "Other"}),
    }
    mutations[case]()
    payload = {"schema_version": "1", "classifications": [item]}
    with pytest.raises(OpenAIClassificationError) as error:
        classify_unresolved_transactions(
            unresolved,
            client_setup=CLIENT_SETUP,
            wtb_master=wtb_master,
            transaction_types=["Expense"],
            vat_options=["No VAT"],
            client=SimpleNamespace(responses=PayloadResponses(payload)),
        )
    assert error.value.api_status == "validation_failed"
    assert error.value.failed_validation_count == 1
    assert (
        error.value.failed_validation_count + error.value.omitted_count
        == len(unresolved)
    )
    __import__("pandas").testing.assert_frame_equal(unresolved, original)


@pytest.mark.parametrize(
    ("returned_ids", "expected_omitted"),
    [
        (["TX000001", "TX000001"], 1),
        (["TX999999"], 2),
        (["TX000001"], 1),
    ],
    ids=["duplicate_ids", "unknown_id", "omitted_transaction"],
)
def test_invalid_mocked_response_ids_leave_transactions_unchanged(
    app_module, wtb_master, returned_ids, expected_omitted
):
    account = active_non_suspense_account(wtb_master)
    unresolved = make_transactions(
        app_module,
        [("First", -50.0, "Suspense"), ("Second", -25.0, "Suspense")],
    )
    original = unresolved.copy(deep=True)
    payload = {
        "schema_version": "1",
        "classifications": [
            {
                "transaction_id": transaction_id,
                "status": "suggested",
                "suggested_wtb_code": account["Code"],
                "suggested_transaction_type": "Expense",
                "suggested_vat_rate": "No VAT",
                "confidence": "high",
                "reason": "Model mock",
            }
            for transaction_id in returned_ids
        ],
    }
    with pytest.raises(OpenAIClassificationError) as error:
        classify_unresolved_transactions(
            unresolved,
            client_setup=CLIENT_SETUP,
            wtb_master=wtb_master,
            transaction_types=["Expense"],
            vat_options=["No VAT"],
            client=SimpleNamespace(responses=PayloadResponses(payload)),
        )
    assert error.value.reason == "validation_failed"
    assert error.value.omitted_count == expected_omitted
    assert (
        error.value.failed_validation_count + error.value.omitted_count
        == len(unresolved)
    )
    __import__("pandas").testing.assert_frame_equal(unresolved, original)


def test_unparseable_output_is_manual_review_failure(app_module, wtb_master):
    unresolved = make_transactions(app_module, [("Unknown vendor", -50.0, "Suspense")])
    original = unresolved.copy(deep=True)
    with pytest.raises(OpenAIClassificationError) as error:
        classify_unresolved_transactions(
            unresolved,
            client_setup=CLIENT_SETUP,
            wtb_master=wtb_master,
            transaction_types=["Expense"],
            vat_options=["No VAT"],
            client=SimpleNamespace(responses=UnparseableResponses()),
        )
    assert error.value.reason == "structured_output_invalid"
    __import__("pandas").testing.assert_frame_equal(unresolved, original)


def test_schema_blocks_model_invented_vat_rate(app_module, wtb_master):
    account = active_non_suspense_account(wtb_master)
    unresolved = make_transactions(app_module, [("Unknown vendor", -50.0, "Suspense")])
    fake_client = SimpleNamespace(responses=FakeResponses(account, vat_rate="17%"))

    with pytest.raises(OpenAIClassificationError, match="request failed"):
        classify_unresolved_transactions(
            unresolved,
            client_setup=CLIENT_SETUP,
            wtb_master=wtb_master,
            transaction_types=["Expense"],
            vat_options=["No VAT", "23%"],
            client=fake_client,
        )


def test_empty_batch_never_calls_openai(wtb_master):
    assert (
        classify_unresolved_transactions(
            __import__("pandas").DataFrame(),
            client_setup=CLIENT_SETUP,
            wtb_master=wtb_master,
            transaction_types=["Expense"],
            vat_options=["No VAT"],
        )
        == []
    )


def test_missing_api_key_is_safe(app_module, wtb_master, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    unresolved = make_transactions(app_module, [("Unknown vendor", -50.0, "Suspense")])

    with pytest.raises(OpenAIClassificationError, match="not configured"):
        classify_unresolved_transactions(
            unresolved,
            client_setup=CLIENT_SETUP,
            wtb_master=wtb_master,
            transaction_types=["Expense"],
            vat_options=["No VAT"],
        )


@pytest.mark.parametrize(
    ("simulation", "reason", "api_calls"),
    [
        ("missing_api_key", "missing_api_key", 0),
        ("timeout", "timeout", 0),
        ("malformed_structured_output", "structured_output_invalid", 0),
        ("unsupported_wtb_code", "validation_failed", 0),
    ],
)
def test_development_simulations_are_safe_and_service_bound(
    app_module, wtb_master, monkeypatch, simulation, reason, api_calls
):
    monkeypatch.setenv("LUCKY_COOKIE_DEV_MODE", "true")
    unresolved = make_transactions(app_module, [("Unknown vendor", -50.0, "Suspense")])
    original = unresolved.copy(deep=True)
    with pytest.raises(OpenAIClassificationError) as error:
        classify_unresolved_transactions(
            unresolved,
            client_setup=CLIENT_SETUP,
            wtb_master=wtb_master,
            transaction_types=["Expense"],
            vat_options=["No VAT"],
            development_simulation=simulation,
        )
    assert error.value.reason == reason
    assert error.value.api_call_count == api_calls
    assert error.value.failed_validation_count == len(unresolved)
    __import__("pandas").testing.assert_frame_equal(unresolved, original)


def test_development_simulation_is_rejected_outside_development_mode(
    app_module, wtb_master, monkeypatch
):
    monkeypatch.delenv("LUCKY_COOKIE_DEV_MODE", raising=False)
    unresolved = make_transactions(app_module, [("Unknown vendor", -50.0, "Suspense")])

    with pytest.raises(OpenAIClassificationError) as error:
        classify_unresolved_transactions(
            unresolved,
            client_setup=CLIENT_SETUP,
            wtb_master=wtb_master,
            transaction_types=["Expense"],
            vat_options=["No VAT"],
            development_simulation="timeout",
        )

    assert error.value.reason == "simulation_disabled"
    assert error.value.api_call_count == 0
    assert error.value.failed_validation_count == len(unresolved)


def test_local_preparation_failures_are_safe(app_module, wtb_master):
    unresolved = make_transactions(app_module, [("Unknown vendor", -50.0, "Suspense")])
    original = unresolved.copy(deep=True)
    with pytest.raises(OpenAIClassificationError) as error:
        classify_unresolved_transactions(
            unresolved,
            client_setup=CLIENT_SETUP,
            wtb_master=wtb_master,
            transaction_types=["Expense"],
            vat_options=[],
        )
    assert error.value.reason == "local_preparation_error"
    assert error.value.api_call_count == 0
    assert error.value.failed_validation_count == len(unresolved)
    __import__("pandas").testing.assert_frame_equal(unresolved, original)


@pytest.mark.parametrize(
    ("exception", "reason"),
    [
        (TimeoutError("slow"), "timeout"),
        (RuntimeError("rate limit exceeded"), "rate_limit"),
        (ConnectionError("offline"), "transport_error"),
        (RuntimeError("server unavailable"), "server_error"),
    ],
)
def test_transport_failures_degrade_without_changing_transactions(
    app_module, wtb_master, exception, reason
):
    unresolved = make_transactions(app_module, [("Unknown vendor", -50.0, "Suspense")])
    original = unresolved.copy(deep=True)
    responses = SimpleNamespace(parse=lambda **kwargs: (_ for _ in ()).throw(exception))
    with pytest.raises(OpenAIClassificationError) as error:
        classify_unresolved_transactions(
            unresolved,
            client_setup=CLIENT_SETUP,
            wtb_master=wtb_master,
            transaction_types=["Expense"],
            vat_options=["No VAT"],
            client=SimpleNamespace(responses=responses),
        )
    assert error.value.reason == reason
    assert error.value.failed_validation_count == len(unresolved)
    __import__("pandas").testing.assert_frame_equal(unresolved, original)


@pytest.mark.parametrize(
    ("response", "reason", "status"),
    [
        (
            SimpleNamespace(
                status="completed",
                output=[
                    SimpleNamespace(
                        type="message",
                        content=[SimpleNamespace(type="refusal", refusal="No")],
                    )
                ],
                output_parsed=None,
                incomplete_details=None,
                usage=SimpleNamespace(input_tokens=4, output_tokens=2),
            ),
            "refusal",
            "refused",
        ),
        (
            SimpleNamespace(
                status="incomplete",
                output=[],
                output_parsed=None,
                incomplete_details=SimpleNamespace(reason="max_output_tokens"),
                usage=SimpleNamespace(input_tokens=4, output_tokens=2),
            ),
            "incomplete_response",
            "incomplete",
        ),
    ],
    ids=["refusal", "incomplete_response"],
)
def test_refusal_and_incomplete_response_degrade_safely(
    app_module, wtb_master, response, reason, status
):
    unresolved = make_transactions(app_module, [("Unknown vendor", -50.0, "Suspense")])
    original = unresolved.copy(deep=True)
    with pytest.raises(OpenAIClassificationError) as error:
        classify_unresolved_transactions(
            unresolved,
            client_setup=CLIENT_SETUP,
            wtb_master=wtb_master,
            transaction_types=["Expense"],
            vat_options=["No VAT"],
            client=SimpleNamespace(responses=ResponseStateResponses(response)),
        )
    assert error.value.reason == reason
    assert error.value.api_status == status
    assert error.value.failed_validation_count == len(unresolved)
    __import__("pandas").testing.assert_frame_equal(unresolved, original)

"""Tests for the isolated OpenAI Responses API boundary."""

from types import SimpleNamespace
from typing import Any

import pytest

from modules.openai_service import (
    OpenAIClassificationError,
    classify_unresolved_transactions,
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
        )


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

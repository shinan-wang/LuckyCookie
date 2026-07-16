"""Regression tests for unresolved-only AI classification proposals."""

import pandas as pd
import pytest
from pydantic import ValidationError

from modules.ai_review import (
    ClassificationProposal,
    apply_confirmed_classification,
    create_classification_response_model,
    select_unresolved_transactions,
    validate_classification_response,
)
from tests.helpers import make_transactions


def active_non_suspense_account(wtb_master):
    return wtb_master[
        (wtb_master["Active"] == "Yes")
        & (wtb_master["Account Name"] != "Suspense")
    ].iloc[0]


def test_selects_only_unresolved_non_mapping_rows(app_module):
    transactions = make_transactions(
        app_module,
        [
            ("Blank", -10.0, ""),
            ("Suspense", -20.0, "Suspense"),
            ("Resolved", -30.0, "Office Supplies"),
            ("Mapped suspense", -40.0, "Suspense"),
        ],
    )
    transactions.loc[3, "Rule Applied"] = "Client Mapping"

    unresolved = select_unresolved_transactions(transactions)

    assert unresolved["Transaction ID"].tolist() == ["TX000001", "TX000002"]


def test_strict_schema_rejects_invented_vat_rate(wtb_master):
    account = active_non_suspense_account(wtb_master)
    response_model = create_classification_response_model(
        [account["Code"]],
        ["Expense"],
        ["No VAT", "23%"],
    )

    with pytest.raises(ValidationError):
        response_model.model_validate(
            {
                "schema_version": "1",
                "classifications": [
                    {
                        "transaction_id": "TX000001",
                        "status": "suggested",
                        "suggested_wtb_code": account["Code"],
                        "suggested_transaction_type": "Expense",
                        "suggested_vat_rate": "17%",
                        "confidence": "high",
                        "reason": "Vendor context",
                    }
                ],
            }
        )


def test_response_requires_exact_transaction_id_set(wtb_master):
    account = active_non_suspense_account(wtb_master)
    response_model = create_classification_response_model(
        [account["Code"]], ["Expense"], ["No VAT"]
    )
    parsed = response_model.model_validate(
        {
            "schema_version": "1",
            "classifications": [
                {
                    "transaction_id": "TX999999",
                    "status": "suggested",
                    "suggested_wtb_code": account["Code"],
                    "suggested_transaction_type": "Expense",
                    "suggested_vat_rate": "No VAT",
                    "confidence": "medium",
                    "reason": "Possible expense",
                }
            ],
        }
    )

    with pytest.raises(ValueError, match="submitted batch"):
        validate_classification_response(
            parsed,
            ["TX000001"],
            {account["Code"]},
            {"Expense"},
            {"No VAT"},
        )


def test_insufficient_evidence_cannot_be_confirmed(app_module, wtb_master):
    account = active_non_suspense_account(wtb_master)
    transactions = make_transactions(app_module, [("Unknown", -10.0, "Suspense")])
    proposal = ClassificationProposal(
        transaction_id="TX000001",
        status="insufficient_evidence",
        suggested_wtb_code=None,
        suggested_transaction_type=None,
        suggested_vat_rate=None,
        confidence="low",
        reason="Not enough evidence",
    )

    with pytest.raises(ValueError, match="cannot be confirmed"):
        apply_confirmed_classification(
            transactions,
            proposal,
            final_wtb_code=account["Code"],
            final_transaction_type="Expense",
            final_vat_rate="No VAT",
            wtb_master=wtb_master,
            transaction_types={"Expense"},
            vat_options={"No VAT"},
        )


def test_human_confirmation_updates_classification_not_vat_amounts(
    app_module, wtb_master
):
    account = active_non_suspense_account(wtb_master)
    transactions = make_transactions(app_module, [("Unknown", -100.0, "Suspense")])
    transactions["VAT Amount"] = 0.0
    original = transactions.copy(deep=True)
    proposal = ClassificationProposal(
        transaction_id="TX000001",
        status="suggested",
        suggested_wtb_code=account["Code"],
        suggested_transaction_type="Expense",
        suggested_vat_rate="23%",
        confidence="medium",
        reason="Likely operating expense",
    )

    updated = apply_confirmed_classification(
        transactions,
        proposal,
        final_wtb_code=account["Code"],
        final_transaction_type="Expense",
        final_vat_rate="23%",
        wtb_master=wtb_master,
        transaction_types={"Expense"},
        vat_options={"No VAT", "23%"},
    )

    pd.testing.assert_frame_equal(transactions, original)
    assert updated.loc[0, "Account"] == account["Account Name"]
    assert updated.loc[0, "VAT Rate"] == "23%"
    assert updated.loc[0, "VAT Amount"] == 0.0
    assert updated.loc[0, "Review Status"] == "Reviewed"


def test_suspense_cannot_be_confirmed_as_resolved(app_module, wtb_master):
    suspense = wtb_master[wtb_master["Account Name"] == "Suspense"].iloc[0]
    transactions = make_transactions(app_module, [("Unknown", -10.0, "Suspense")])
    proposal = ClassificationProposal(
        "TX000001", "suggested", suspense["Code"], "Other", "No VAT", "low", "Unclear"
    )

    with pytest.raises(ValueError, match="Suspense cannot be confirmed"):
        apply_confirmed_classification(
            transactions,
            proposal,
            final_wtb_code=suspense["Code"],
            final_transaction_type="Other",
            final_vat_rate="No VAT",
            wtb_master=wtb_master,
            transaction_types={"Other"},
            vat_options={"No VAT"},
        )

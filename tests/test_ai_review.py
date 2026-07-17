"""Regression tests for unresolved-only AI classification proposals."""

from contextlib import nullcontext
from types import SimpleNamespace

import pandas as pd
import pytest
from pydantic import ValidationError

from modules.ai_review import (
    ClassificationProposal,
    apply_confirmed_classification,
    bind_proposal_snapshots,
    proposal_matches_snapshot,
    create_classification_response_model,
    select_unresolved_transactions,
    validate_classification_response,
)
from modules.openai_service import OpenAIClassificationError
from tests.helpers import CLIENT_SETUP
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


def test_proposal_snapshot_invalidates_when_classification_input_changes(app_module):
    transactions = make_transactions(app_module, [("Original vendor", -10.0, "Suspense")])
    proposal = ClassificationProposal(
        "TX000001", "suggested", "1000.1", "Expense", "No VAT", "high", "Reason"
    )
    bound = bind_proposal_snapshots(
        [proposal],
        transactions,
        client_setup={"jurisdiction": "Ireland", "client_type": "Other", "vat_registered": "Yes"},
        transaction_types=["Expense"],
        vat_options=["No VAT"],
        wtb_master=app_module.WTB_MASTER,
    )[0]
    changed = transactions.copy()
    changed.at[0, "Description"] = "Changed vendor payment"

    assert proposal_matches_snapshot(
        bound,
        transactions.iloc[0],
        client_setup={"jurisdiction": "Ireland", "client_type": "Other", "vat_registered": "Yes"},
        transaction_types=["Expense"],
        vat_options=["No VAT"],
        wtb_master=app_module.WTB_MASTER,
    )
    assert not proposal_matches_snapshot(
        bound,
        changed.iloc[0],
        client_setup={"jurisdiction": "Ireland", "client_type": "Other", "vat_registered": "Yes"},
        transaction_types=["Expense"],
        vat_options=["No VAT"],
        wtb_master=app_module.WTB_MASTER,
    )


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("Account Group", "Changed account group"),
        ("P&L / Balance Sheet", "Changed statement classification"),
        ("Code", "CHANGED-CODE"),
        ("Account Name", "Renamed account"),
        ("Active", "No"),
    ],
    ids=[
        "account_group",
        "profit_and_loss_balance_sheet",
        "code",
        "account_name",
        "active_status",
    ],
)
def test_direct_apply_rejects_each_active_chart_snapshot_change(
    app_module, wtb_master, column, value
):
    account = active_non_suspense_account(wtb_master)
    transactions = make_transactions(app_module, [("Original vendor", -10.0, "Suspense")])
    original = transactions.copy(deep=True)
    proposal = ClassificationProposal(
        "TX000001", "suggested", account["Code"], "Expense", "No VAT", "high", "Reason"
    )
    bound = bind_proposal_snapshots(
        [proposal], transactions, client_setup=CLIENT_SETUP, transaction_types=["Expense"],
        vat_options=["No VAT"], wtb_master=wtb_master,
    )[0]
    changed_chart = wtb_master.copy()
    changed_chart.at[account.name, column] = value

    with pytest.raises(ValueError, match="stale"):
        apply_confirmed_classification(
            transactions, bound, final_wtb_code=account["Code"],
            final_transaction_type="Expense", final_vat_rate="No VAT",
            wtb_master=changed_chart, client_setup=CLIENT_SETUP,
            transaction_types={"Expense"}, vat_options={"No VAT"},
        )
    pd.testing.assert_frame_equal(transactions, original)


def test_failed_retry_preserves_validated_proposals_and_financial_state(
    app_module, monkeypatch, wtb_master
):
    account = active_non_suspense_account(wtb_master)
    transactions = make_transactions(app_module, [("Unknown", -10.0, "Suspense")])
    proposal = bind_proposal_snapshots(
        [ClassificationProposal("TX000001", "suggested", account["Code"], "Expense", "No VAT", "high", "Reason")],
        transactions, client_setup=CLIENT_SETUP, transaction_types=app_module.TRANSACTION_TYPES,
        vat_options=["No VAT"], wtb_master=app_module.WTB_MASTER,
    )[0]
    journal = pd.DataFrame({"Entry No.": [1]})
    general_ledger = pd.DataFrame({"Account": ["Bank"]})
    trial_balance = pd.DataFrame({"Code": ["1000.1"]})
    trial_balance_validation = {"balanced": True}
    financial_transactions = transactions.copy(deep=True)
    original_transactions = transactions.copy(deep=True)

    class FakeStreamlit:
        session_state = {
            "ai_classification_proposals": [proposal.to_dict()],
            "ai_classification_client_id": CLIENT_SETUP["client_id"],
            "ai_classification_generation": 4,
            "standardised_transactions": financial_transactions,
            "journal_entries": journal,
            "general_ledger": general_ledger,
            "trial_balance": trial_balance,
            "trial_balance_validation": trial_balance_validation,
            "manual_vat_transaction_ids": ["TX000001"],
        }
        column_config = SimpleNamespace(
            CheckboxColumn=lambda *args, **kwargs: None,
            SelectboxColumn=lambda *args, **kwargs: None,
        )

        def button(self, *args, **kwargs):
            return kwargs.get("key") == "classify_unresolved_with_ai"

        def spinner(self, *args, **kwargs):
            return nullcontext()

        def caption(self, *args, **kwargs):
            pass

        def subheader(self, *args, **kwargs):
            pass

        def warning(self, *args, **kwargs):
            pass

        def data_editor(self, frame, **kwargs):
            return frame

    fake_st = FakeStreamlit()
    monkeypatch.setattr(app_module, "st", fake_st)
    monkeypatch.setattr(app_module, "start_ai_run", lambda *args, **kwargs: object())
    monkeypatch.setattr(
        app_module,
        "finish_ai_run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ValidationError.from_exception_data(
                "Telemetry", [{"type": "missing", "loc": ("field",), "input": {}}]
            )
        ),
    )
    monkeypatch.setattr(
        app_module,
        "run_unresolved_classification",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            OpenAIClassificationError("Unavailable", reason="timeout", failed_validation_count=1)
        ),
    )

    returned = app_module.render_ai_classification_review(transactions, CLIENT_SETUP, ["No VAT"])

    assert fake_st.session_state["ai_classification_proposals"] == [proposal.to_dict()]
    assert fake_st.session_state["standardised_transactions"] is financial_transactions
    assert fake_st.session_state["journal_entries"] is journal
    assert fake_st.session_state["general_ledger"] is general_ledger
    assert fake_st.session_state["trial_balance"] is trial_balance
    assert fake_st.session_state["trial_balance_validation"] is trial_balance_validation
    assert fake_st.session_state["manual_vat_transaction_ids"] == ["TX000001"]
    pd.testing.assert_frame_equal(returned, original_transactions)
    pd.testing.assert_frame_equal(transactions, original_transactions)


def test_record_ai_run_swallows_other_local_telemetry_exceptions(app_module, monkeypatch):
    monkeypatch.setattr(
        app_module,
        "finish_ai_run",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("local telemetry error")),
    )

    app_module.record_ai_run(
        object(),
        ai_validated_count=0,
        ai_failed_validation_count=1,
        ai_omitted_count=0,
        api_call_count=0,
        input_tokens=None,
        output_tokens=None,
        api_status="local_failure",
        fallback_reason="local_preparation_error",
    )


def test_telemetry_startup_failure_preserves_state_without_openai_call(
    app_module, monkeypatch, wtb_master
):
    account = active_non_suspense_account(wtb_master)
    transactions = make_transactions(app_module, [("Unknown", -10.0, "Suspense")])
    original_transactions = transactions.copy(deep=True)
    proposal = bind_proposal_snapshots(
        [
            ClassificationProposal(
                "TX000001", "suggested", account["Code"], "Expense", "No VAT", "high", "Reason"
            )
        ],
        transactions,
        client_setup=CLIENT_SETUP,
        transaction_types=app_module.TRANSACTION_TYPES,
        vat_options=["No VAT"],
        wtb_master=app_module.WTB_MASTER,
    )[0]
    financial_transactions = transactions.copy(deep=True)
    journal = pd.DataFrame({"Entry No.": [1]})
    general_ledger = pd.DataFrame({"Account": ["Bank"]})
    trial_balance = pd.DataFrame({"Code": ["1000.1"]})
    trial_balance_validation = {"balanced": True}
    warnings: list[str] = []
    fake_st = SimpleNamespace(
        session_state={
            "ai_classification_proposals": [proposal.to_dict()],
            "ai_classification_client_id": CLIENT_SETUP["client_id"],
            "ai_classification_generation": 4,
            "standardised_transactions": financial_transactions,
            "manual_vat_transaction_ids": ["TX000001"],
            "journal_entries": journal,
            "general_ledger": general_ledger,
            "trial_balance": trial_balance,
            "trial_balance_validation": trial_balance_validation,
        },
        column_config=SimpleNamespace(
            CheckboxColumn=lambda *args, **kwargs: None,
            SelectboxColumn=lambda *args, **kwargs: None,
        ),
        button=lambda *args, **kwargs: kwargs.get("key") == "classify_unresolved_with_ai",
        spinner=lambda *args, **kwargs: nullcontext(),
        caption=lambda *args, **kwargs: None,
        subheader=lambda *args, **kwargs: None,
        warning=warnings.append,
        data_editor=lambda frame, **kwargs: frame,
    )
    openai_attempted = False

    def unexpected_openai_call(*args, **kwargs):
        nonlocal openai_attempted
        openai_attempted = True
        raise AssertionError("OpenAI must not be called after telemetry startup failure")

    monkeypatch.setattr(app_module, "st", fake_st)
    monkeypatch.setattr(
        app_module,
        "start_ai_run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ValidationError.from_exception_data(
                "Telemetry", [{"type": "missing", "loc": ("client_id",), "input": {}}]
            )
        ),
    )
    monkeypatch.setattr(app_module, "run_unresolved_classification", unexpected_openai_call)

    returned = app_module.render_ai_classification_review(transactions, CLIENT_SETUP, ["No VAT"])

    assert any("AI classification is currently unavailable" in warning for warning in warnings)
    assert not openai_attempted
    assert fake_st.session_state["ai_classification_proposals"] == [proposal.to_dict()]
    assert fake_st.session_state["standardised_transactions"] is financial_transactions
    assert fake_st.session_state["manual_vat_transaction_ids"] == ["TX000001"]
    assert fake_st.session_state["journal_entries"] is journal
    assert fake_st.session_state["general_ledger"] is general_ledger
    assert fake_st.session_state["trial_balance"] is trial_balance
    assert fake_st.session_state["trial_balance_validation"] is trial_balance_validation
    pd.testing.assert_frame_equal(transactions, original_transactions)
    pd.testing.assert_frame_equal(returned, original_transactions)


def test_failure_cleanup_preserves_bookkeeping_and_vat_session_state(app_module):
    journal = pd.DataFrame({"Entry No.": [1]})
    ledger = pd.DataFrame({"Account": ["Bank"]})
    trial_balance = pd.DataFrame({"Code": ["1000.1"]})
    session = {
        "ai_classification_proposals": [{"transaction_id": "TX000001"}],
        "ai_classification_client_id": "acme_ltd",
        "ai_classification_generation": 3,
        "manual_vat_transaction_ids": ["TX000001"],
        "standardised_transactions": pd.DataFrame({"VAT Amount": [2.3]}),
        "journal_entries": journal,
        "general_ledger": ledger,
        "trial_balance": trial_balance,
        "trial_balance_validation": {"balanced": True},
    }

    app_module.clear_ai_classification_state(session)

    assert session["ai_classification_proposals"] == []
    assert session["ai_classification_client_id"] is None
    assert session["ai_classification_generation"] == 4
    assert session["manual_vat_transaction_ids"] == ["TX000001"]
    assert session["standardised_transactions"].loc[0, "VAT Amount"] == 2.3
    assert session["journal_entries"] is journal
    assert session["general_ledger"] is ledger
    assert session["trial_balance"] is trial_balance
    assert session["trial_balance_validation"] == {"balanced": True}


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


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("suggested_wtb_code", "NOT-A-CHART-CODE"),
        ("suggested_vat_rate", "17%"),
        ("confidence", "certain"),
        ("suggested_transaction_type", "Invented type"),
    ],
)
def test_strict_schema_rejects_invented_enum_values(wtb_master, field, value):
    account = active_non_suspense_account(wtb_master)
    response_model = create_classification_response_model(
        [account["Code"]], ["Expense"], ["No VAT"]
    )
    payload = {
        "schema_version": "1",
        "classifications": [
            {
                "transaction_id": "TX000001",
                "status": "suggested",
                "suggested_wtb_code": account["Code"],
                "suggested_transaction_type": "Expense",
                "suggested_vat_rate": "No VAT",
                "confidence": "high",
                "reason": "Vendor context",
            }
        ],
    }
    payload["classifications"][0][field] = value

    with pytest.raises(ValidationError):
        response_model.model_validate(payload)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda item: item.pop("reason"),
        lambda item: item.update({"unexpected": "not allowed"}),
    ],
    ids=["missing_required_field", "unexpected_extra_field"],
)
def test_strict_schema_rejects_missing_and_extra_fields(wtb_master, mutate):
    account = active_non_suspense_account(wtb_master)
    response_model = create_classification_response_model(
        [account["Code"]], ["Expense"], ["No VAT"]
    )
    item = {
        "transaction_id": "TX000001",
        "status": "suggested",
        "suggested_wtb_code": account["Code"],
        "suggested_transaction_type": "Expense",
        "suggested_vat_rate": "No VAT",
        "confidence": "high",
        "reason": "Vendor context",
    }
    mutate(item)

    with pytest.raises(ValidationError):
        response_model.model_validate({"schema_version": "1", "classifications": [item]})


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


@pytest.mark.parametrize(
    ("returned_ids", "submitted_ids", "error"),
    [
        (["TX000001", "TX000001"], ["TX000001"], "duplicate"),
        (["TX999999"], ["TX000001"], "submitted batch"),
        (["TX000001"], ["TX000001", "TX000002"], "submitted batch"),
    ],
    ids=["duplicate_ids", "unknown_id", "omitted_requested_transaction"],
)
def test_local_validation_rejects_invalid_response_id_sets(
    wtb_master, returned_ids, submitted_ids, error
):
    account = active_non_suspense_account(wtb_master)
    response_model = create_classification_response_model(
        [account["Code"]], ["Expense"], ["No VAT"]
    )
    parsed = response_model.model_validate(
        {
            "schema_version": "1",
            "classifications": [
                {
                    "transaction_id": transaction_id,
                    "status": "suggested",
                    "suggested_wtb_code": account["Code"],
                    "suggested_transaction_type": "Expense",
                    "suggested_vat_rate": "No VAT",
                    "confidence": "high",
                    "reason": "Vendor context",
                }
                for transaction_id in returned_ids
            ],
        }
    )

    with pytest.raises(ValueError, match=error):
        validate_classification_response(
            parsed,
            submitted_ids,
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
            client_setup={},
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

    proposal = bind_proposal_snapshots(
        [proposal],
        transactions,
        client_setup={},
        transaction_types=["Expense"],
        vat_options=["No VAT", "23%"],
        wtb_master=wtb_master,
    )[0]
    updated = apply_confirmed_classification(
        transactions,
        proposal,
        final_wtb_code=account["Code"],
        final_transaction_type="Expense",
        final_vat_rate="23%",
        wtb_master=wtb_master,
        client_setup={},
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

    proposal = bind_proposal_snapshots(
        [proposal],
        transactions,
        client_setup={},
        transaction_types=["Other"],
        vat_options=["No VAT"],
        wtb_master=wtb_master,
    )[0]
    with pytest.raises(ValueError, match="Suspense cannot be confirmed"):
        apply_confirmed_classification(
            transactions,
            proposal,
            final_wtb_code=suspense["Code"],
            final_transaction_type="Other",
            final_vat_rate="No VAT",
            wtb_master=wtb_master,
            client_setup={},
            transaction_types={"Other"},
            vat_options={"No VAT"},
        )

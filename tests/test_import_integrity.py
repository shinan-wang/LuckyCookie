"""Regression tests for fail-closed transaction import integrity."""

import pandas as pd
import pytest

from modules.import_integrity import (
    detect_currency_columns,
    detect_mixed_currency_upload,
    infer_date_column_format,
    parse_date_column,
)
from tests.helpers import CLIENT_SETUP


def standardise(
    app,
    raw: pd.DataFrame,
    *,
    amount_mode: str,
    amount_column: str = "Amount",
    money_in_column: str = "Money In",
    money_out_column: str = "Money Out",
    transaction_type_column: str | None = None,
):
    return app.build_standardised_dataframe(
        raw_data=raw,
        date_column="Date",
        description_column="Description",
        reference_column=app.NONE_COLUMN,
        vendor_column=app.NONE_COLUMN,
        invoice_column=app.NONE_COLUMN,
        balance_column=app.NONE_COLUMN,
        amount_mode=amount_mode,
        amount_column=amount_column,
        money_in_column=money_in_column,
        money_out_column=money_out_column,
        client_setup=CLIENT_SETUP,
        transaction_type_column=transaction_type_column or app.NONE_COLUMN,
    )


@pytest.mark.parametrize(
    ("field", "value", "expected_text"),
    [
        ("Money In", "-45.20", "-45.20"),
        ("Money Out", "(45.20)", "(45.20)"),
    ],
)
def test_negative_split_values_are_quarantined(
    app_module, field, value, expected_text
):
    raw = pd.DataFrame(
        {
            "Date": ["2026-01-03"],
            "Description": ["Ambiguous"],
            "Money In": [value if field == "Money In" else ""],
            "Money Out": [value if field == "Money Out" else ""],
        }
    )

    result = standardise(app_module, raw, amount_mode=app_module.AMOUNT_MODE_SPLIT)

    assert result.loc[0, ["Money In", "Money Out", "Amount"]].tolist() == [0.0, 0.0, 0.0]
    assert result.at[0, "Review Status"] == app_module.NEEDS_REVIEW
    assert expected_text in result.at[0, "Notes"]
    assert f"found in {field} column" in result.at[0, "Notes"]
    _, journal = app_module.generate_journal_entries(result)
    assert journal.empty


def test_positive_split_money_out_remains_valid(app_module):
    raw = pd.DataFrame(
        {
            "Date": ["2026-01-03"],
            "Description": ["Valid payment"],
            "Money In": [""],
            "Money Out": ["45.20"],
        }
    )
    result = standardise(app_module, raw, amount_mode=app_module.AMOUNT_MODE_SPLIT)
    assert result.at[0, "Amount"] == -45.2
    assert result.at[0, "Review Status"] == "Pending"


def test_mixed_currency_upload_is_blocking_and_sorted():
    raw = pd.DataFrame({"Currency": [" usd ", "EUR", "cad", "GBP", None]})
    result = detect_mixed_currency_upload(raw)
    assert result.is_blocking
    assert result.detected_column == "Currency"
    assert result.recognised_codes == ("CAD", "EUR", "GBP", "USD")
    assert "(CAD, EUR, GBP, USD)" in str(result.error_message)


def test_single_currency_and_non_currency_columns_are_not_blocking():
    assert not detect_mixed_currency_upload(
        pd.DataFrame({"Currency": ["EUR", " eur ", None]})
    ).is_blocking
    assert not detect_mixed_currency_upload(
        pd.DataFrame({"Category": ["Sales", "Rent", "Payroll"]})
    ).is_blocking


def test_currency_like_threshold_uses_nonblank_values_only():
    below = pd.DataFrame({"Maybe Currency": ["EUR", "USD", "GBP", "CAD", "other", "other"]})
    at_threshold = pd.DataFrame(
        {"Currency": ["EUR", " usd ", "GBP", "CAD", "other", None, ""]}
    )
    assert detect_currency_columns(below) == []
    assert len(detect_currency_columns(at_threshold)) == 1


def test_recomputed_currency_result_clears_stale_blocker(app_module):
    session = {
        app_module.IMPORT_INTEGRITY_BLOCKER_KEY: detect_mixed_currency_upload(
            pd.DataFrame({"Currency": ["EUR", "USD"]})
        ).to_dict()
    }
    assert not app_module.is_engagement_safe_for_accounting_outputs(session)
    session[app_module.IMPORT_INTEGRITY_BLOCKER_KEY] = detect_mixed_currency_upload(
        pd.DataFrame({"Currency": ["EUR", "EUR"]})
    ).to_dict()
    assert app_module.is_engagement_safe_for_accounting_outputs(session)


def test_stored_currency_blocker_prevents_navigation_and_exports(app_module):
    raw = pd.DataFrame(
        {"Date": ["2026-01-01"], "Description": ["Sale"], "Amount": [10.0]}
    )
    transactions = standardise(
        app_module, raw, amount_mode=app_module.AMOUNT_MODE_SINGLE
    )
    session = {
        "client_setup": CLIENT_SETUP,
        "raw_data": raw,
        "standardised_transactions": transactions,
        "wizard_review_complete": True,
        "wizard_review_snapshot": None,
        app_module.IMPORT_INTEGRITY_BLOCKER_KEY: detect_mixed_currency_upload(
            pd.DataFrame({"Currency": ["EUR", "USD"]})
        ).to_dict(),
    }
    session["wizard_review_snapshot"] = app_module.review_input_snapshot(session)
    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_REVIEW
    assert not app_module.can_continue_from_wizard_step(
        session, app_module.WIZARD_STEP_REVIEW
    )
    assert app_module.current_export_mode(session) is None
    assert app_module.prepare_export_download(session, CLIENT_SETUP) is None


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["03/01/2026", "04/01/2026"], "dayfirst"),
        (["03/01/2026", "13/01/2026"], "dayfirst"),
        (["01/13/2026", "02/14/2026"], "monthfirst"),
    ],
)
def test_date_format_is_inferred_per_column(values, expected):
    assert infer_date_column_format(pd.Series(values)) == expected


def test_iso_slash_and_dot_dates_parse_consistently():
    parsed = parse_date_column(
        pd.Series(["2026-01-03", "04/01/2026", "13.01.2026"])
    )
    assert parsed.dt.strftime("%Y-%m-%d").tolist() == [
        "2026-01-03",
        "2026-01-04",
        "2026-01-13",
    ]


def test_iso_datetime_with_timezone_is_normalized():
    parsed = parse_date_column(pd.Series(["2026-01-03T10:30:00Z"]))
    assert parsed.iloc[0] == pd.Timestamp("2026-01-03 10:30:00")


def test_invalid_date_is_retained_and_quarantined(app_module):
    raw = pd.DataFrame(
        {"Date": ["31/31/2026"], "Description": ["Bad date"], "Amount": [100.0]}
    )
    result = standardise(app_module, raw, amount_mode=app_module.AMOUNT_MODE_SINGLE)
    assert len(result) == 1
    assert pd.isna(result.at[0, "Date"])
    assert result.at[0, "Amount"] == 0.0
    assert result.at[0, "Review Status"] == app_module.NEEDS_REVIEW
    assert "31/31/2026" in result.at[0, "Notes"]
    _, journal = app_module.generate_journal_entries(result)
    assert journal.empty


def test_ddmmyyyy_dates_drive_chronological_general_ledger(app_module):
    raw = pd.DataFrame(
        {
            "Date": ["13/01/2026", "03/01/2026", "04/01/2026"],
            "Description": ["Third", "First", "Second"],
            "Amount": [30.0, 10.0, 20.0],
        }
    )
    transactions = standardise(
        app_module, raw, amount_mode=app_module.AMOUNT_MODE_SINGLE
    )
    transactions["Account"] = "Consulting Revenue"
    _, journal = app_module.generate_journal_entries(transactions)
    ledger = app_module.generate_general_ledger(journal)
    bank = ledger[ledger["Account"] == "Bank"].reset_index(drop=True)
    assert bank["Date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2026-01-03",
        "2026-01-04",
        "2026-01-13",
    ]
    assert bank["Running Balance"].tolist() == [10.0, 30.0, 60.0]


@pytest.mark.parametrize("value", ["", "  ", None])
def test_blank_mapped_transaction_type_is_quarantined(app_module, value):
    raw = pd.DataFrame(
        {"Date": ["2026-01-01"], "Description": ["Unknown"], "Amount": [100], "Type": [value]}
    )
    result = standardise(
        app_module,
        raw,
        amount_mode=app_module.AMOUNT_MODE_SINGLE,
        transaction_type_column="Type",
    )
    assert result.at[0, "Amount"] == 0.0
    assert result.at[0, "Review Status"] == app_module.NEEDS_REVIEW
    assert "Unknown transaction type: (blank)" in result.at[0, "Notes"]


def test_unknown_mapped_transaction_type_has_no_sign_fallback_or_journal(app_module):
    raw = pd.DataFrame(
        {"Date": ["2026-01-01"], "Description": ["Transfer"], "Amount": [100], "Type": [" Transfer "]}
    )
    result = standardise(
        app_module,
        raw,
        amount_mode=app_module.AMOUNT_MODE_SINGLE,
        transaction_type_column="Type",
    )
    assert result.loc[0, ["Money In", "Money Out", "Amount"]].tolist() == [0.0, 0.0, 0.0]
    assert "Unknown transaction type: 'Transfer'" in result.at[0, "Notes"]
    _, journal = app_module.generate_journal_entries(result)
    assert journal.empty


@pytest.mark.parametrize("alias", ["receipt", "withdrawal", "CR", "DR"])
def test_existing_direction_aliases_remain_supported(app_module, alias):
    raw = pd.DataFrame(
        {"Date": ["2026-01-01"], "Description": [alias], "Amount": [25], "Type": [alias]}
    )
    result = standardise(
        app_module,
        raw,
        amount_mode=app_module.AMOUNT_MODE_SINGLE,
        transaction_type_column="Type",
    )
    assert abs(result.at[0, "Amount"]) == 25.0
    assert result.at[0, "Review Status"] == "Pending"


def test_every_existing_direction_alias_remains_supported(app_module):
    for alias, expected_direction in app_module.TRANSACTION_DIRECTION_ALIASES.items():
        assert app_module.normalize_transaction_direction(alias) == expected_direction


def test_unmapped_transaction_type_keeps_legacy_sign_fallback(app_module):
    raw = pd.DataFrame(
        {"Date": ["2026-01-01", "2026-01-02"], "Description": ["In", "Out"], "Amount": [10, -5]}
    )
    result = standardise(app_module, raw, amount_mode=app_module.AMOUNT_MODE_SINGLE)
    assert result["Amount"].tolist() == [10.0, -5.0]


@pytest.mark.parametrize("blank", ["", "   ", None, float("nan")])
def test_blank_single_amount_is_missing_and_not_posted(app_module, blank):
    raw = pd.DataFrame(
        {"Date": ["2026-01-01"], "Description": ["Missing"], "Amount": [blank]}
    )
    result = standardise(app_module, raw, amount_mode=app_module.AMOUNT_MODE_SINGLE)
    assert result.at[0, "Review Status"] == app_module.NEEDS_REVIEW
    assert app_module.NOTE_MISSING_AMOUNT in result.at[0, "Notes"]
    _, journal = app_module.generate_journal_entries(result)
    assert journal.empty


def test_explicit_zero_is_not_missing(app_module):
    raw = pd.DataFrame(
        {"Date": ["2026-01-01"], "Description": ["Zero"], "Amount": [0.0]}
    )
    result = standardise(app_module, raw, amount_mode=app_module.AMOUNT_MODE_SINGLE)
    assert app_module.NOTE_MISSING_AMOUNT not in result.at[0, "Notes"]
    assert result.at[0, "Review Status"] == "Pending"


def test_both_blank_split_amounts_are_missing(app_module):
    raw = pd.DataFrame(
        {"Date": ["2026-01-01"], "Description": ["Missing"], "Money In": [""], "Money Out": [None]}
    )
    result = standardise(app_module, raw, amount_mode=app_module.AMOUNT_MODE_SPLIT)
    assert result.at[0, "Review Status"] == app_module.NEEDS_REVIEW
    assert app_module.NOTE_MISSING_AMOUNT in result.at[0, "Notes"]


def test_one_blank_split_leg_with_valid_amount_is_not_missing(app_module):
    raw = pd.DataFrame(
        {"Date": ["2026-01-01"], "Description": ["Valid"], "Money In": [""], "Money Out": [12.5]}
    )
    result = standardise(app_module, raw, amount_mode=app_module.AMOUNT_MODE_SPLIT)
    assert result.at[0, "Amount"] == -12.5
    assert app_module.NOTE_MISSING_AMOUNT not in result.at[0, "Notes"]

"""Regression tests for single-amount transaction direction mapping."""

import pandas as pd
import pytest

from tests.helpers import CLIENT_SETUP


def standardise(app, amounts, transaction_types=None):
    raw = pd.DataFrame(
        {
            "Date": ["2026-01-05"] * len(amounts),
            "Description": [f"Row {index}" for index in range(len(amounts))],
            "Amount": amounts,
        }
    )
    transaction_type_column = app.NONE_COLUMN
    if transaction_types is not None:
        raw["Type"] = transaction_types
        transaction_type_column = "Type"

    return app.build_standardised_dataframe(
        raw_data=raw,
        date_column="Date",
        description_column="Description",
        reference_column=app.NONE_COLUMN,
        vendor_column=app.NONE_COLUMN,
        invoice_column=app.NONE_COLUMN,
        balance_column=app.NONE_COLUMN,
        amount_mode=app.AMOUNT_MODE_SINGLE,
        amount_column="Amount",
        money_in_column=app.NONE_COLUMN,
        money_out_column=app.NONE_COLUMN,
        client_setup=CLIENT_SETUP,
        transaction_type_column=transaction_type_column,
    )


def test_amount_with_income_and_expense(app_module):
    result = standardise(app_module, [125.0, 40.0], ["Income", "Expense"])

    assert result["Money In"].tolist() == [125.0, 0.0]
    assert result["Money Out"].tolist() == [0.0, 40.0]
    assert result["Amount"].tolist() == [125.0, -40.0]


def test_amount_with_lowercase_income_and_expense(app_module):
    result = standardise(app_module, [80.0, 25.0], ["income", "expense"])

    assert result["Money In"].tolist() == [80.0, 0.0]
    assert result["Money Out"].tolist() == [0.0, 25.0]


def test_amount_with_debit_and_credit(app_module):
    result = standardise(app_module, [30.0, 90.0], ["Debit", "Credit"])

    assert result["Money In"].tolist() == [0.0, 90.0]
    assert result["Money Out"].tolist() == [30.0, 0.0]
    assert result["Amount"].tolist() == [-30.0, 90.0]


def test_amount_without_transaction_type_keeps_sign_fallback(app_module):
    result = standardise(app_module, [100.0, -45.0])

    assert result["Money In"].tolist() == [100.0, 0.0]
    assert result["Money Out"].tolist() == [0.0, 45.0]
    assert result["Amount"].tolist() == [100.0, -45.0]


def test_unknown_transaction_type_values_are_reported(app_module):
    raw = pd.DataFrame({"Type": ["Income", " Mystery ", "EXPENSE", "mystery"]})

    assert app_module.unsupported_transaction_type_values(raw, "Type") == ["Mystery"]


def test_transaction_type_mapping_ignores_whitespace_and_case(app_module):
    result = standardise(
        app_module,
        [60.0, 15.0, 20.0, 35.0],
        ["  InCoMe ", " EXPENSE  ", " cReDiT ", "  dEbIt"],
    )

    assert result["Money In"].tolist() == [60.0, 0.0, 20.0, 0.0]
    assert result["Money Out"].tolist() == [0.0, 15.0, 0.0, 35.0]


@pytest.mark.parametrize(
    "header",
    ["Type", "Transaction Type", "Entry Type", "Direction", "Income/Expense", "Debit/Credit"],
)
def test_common_transaction_type_headers_are_detected(app_module, header):
    raw = pd.DataFrame({"Amount": [10.0], header: ["Income"]})

    assert app_module.detect_transaction_type_column(raw) == header


def test_transaction_type_column_is_detected_from_mostly_supported_values(app_module):
    raw = pd.DataFrame(
        {
            "Amount": [10.0, 20.0, 30.0, 40.0, 50.0],
            "Category": ["Debit", "Credit", " debit ", "Other", "CREDIT"],
        }
    )

    assert app_module.detect_transaction_type_column(raw) == "Category"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("Receipt", "money_in"), ("CR", "money_in"), ("Payment", "money_out"), ("DR", "money_out")],
)
def test_common_direction_synonyms_are_supported(app_module, value, expected):
    assert app_module.normalize_transaction_direction(value) == expected

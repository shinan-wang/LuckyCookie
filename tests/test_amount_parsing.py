"""Regression tests for amount parsing and unparseable detection."""

import numpy as np
import pandas as pd
import pytest

from tests.helpers import CLIENT_SETUP


@pytest.mark.parametrize(
    "value",
    ["", None, np.nan, "   ", "nan", "none"],
)
def test_blank_values_are_legitimate_zero(app_module, value):
    assert app_module.parse_amount_value(value) == 0.0
    assert app_module.clean_numeric_amount(value) == 0.0


@pytest.mark.parametrize(
    "value,expected",
    [
        ("1230.00", 1230.0),
        (-42.5, -42.5),
        (500, 500.0),
        ("-500.25", -500.25),
    ],
)
def test_normal_numeric_values(app_module, value, expected):
    assert app_module.parse_amount_value(value) == expected
    assert app_module.clean_numeric_amount(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        ("1,230.00", 1230.0),
        ("12,345,678.99", 12345678.99),
        ("1,230", 1230.0),
    ],
)
def test_comma_thousands(app_module, value, expected):
    assert app_module.parse_amount_value(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        ("€1,230.00", 1230.0),
        ("HK$99.50", 99.5),
        ("£500.00", 500.0),
    ],
)
def test_currency_symbols(app_module, value, expected):
    assert app_module.parse_amount_value(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        ("(500.00)", -500.0),
        ("(1,230.00)", -1230.0),
    ],
)
def test_parentheses_negatives(app_module, value, expected):
    assert app_module.parse_amount_value(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        ("500.00 DR", -500.0),
        ("1,230.00DR", -1230.0),
    ],
)
def test_dr_suffix(app_module, value, expected):
    assert app_module.parse_amount_value(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        ("500.00 CR", 500.0),
        ("750CR", 750.0),
    ],
)
def test_cr_suffix(app_module, value, expected):
    assert app_module.parse_amount_value(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        ("1.230,00", 1230.0),
        ("1.234.567,89", 1234567.89),
        ("1230,50", 1230.5),
    ],
)
def test_european_formats(app_module, value, expected):
    assert app_module.parse_amount_value(value) == expected


@pytest.mark.parametrize("value", ["abc", "N/A", "12.34.56,7,8", "DR"])
def test_unparseable_non_blank_returns_none(app_module, value):
    assert app_module.parse_amount_value(value) is None
    assert app_module.clean_numeric_amount(value) == 0.0


def test_blank_cells_not_reported_as_parse_failures(app_module):
    raw = pd.DataFrame({"Amt": ["", None, "100.00"]})
    issues = app_module.detect_unparseable_amounts(raw, {"Amount": "Amt"})
    assert issues == []


def test_unparseable_non_blank_values_detected(app_module):
    raw = pd.DataFrame({"Amt": ["12x.z", "100.00"]})
    issues = app_module.detect_unparseable_amounts(raw, {"Amount": "Amt"})
    assert len(issues) == 1
    assert issues[0]["value"] == "12x.z"
    assert issues[0]["file_row"] == 2


def test_flag_unparseable_marks_needs_review(app_module):
    raw = pd.DataFrame({"Date": ["2026-01-05"], "Details": ["Broken"], "Amt": ["bad"]})
    tx = app_module.build_standardised_dataframe(
        raw_data=raw,
        date_column="Date",
        description_column="Details",
        reference_column=app_module.NONE_COLUMN,
        vendor_column=app_module.NONE_COLUMN,
        invoice_column=app_module.NONE_COLUMN,
        balance_column=app_module.NONE_COLUMN,
        amount_mode=app_module.AMOUNT_MODE_SINGLE,
        amount_column="Amt",
        money_in_column=app_module.NONE_COLUMN,
        money_out_column=app_module.NONE_COLUMN,
        client_setup=CLIENT_SETUP,
    )
    issues = app_module.detect_unparseable_amounts(raw, {"Amount": "Amt"})
    flagged = app_module.flag_unparseable_amount_rows(tx, issues)
    assert flagged["Review Status"].iloc[0] == app_module.NEEDS_REVIEW
    assert app_module.NOTE_UNPARSEABLE_AMOUNT in flagged["Notes"].iloc[0]

"""Tests for display-only currency-aware monetary table presentation."""

import pytest


@pytest.mark.parametrize(
    ("currency_label", "expected_symbol"),
    [
        ("EUR (€)", "€"),
        ("GBP (£)", "£"),
        ("USD ($)", "$"),
    ],
)
def test_currency_aware_monetary_headers_use_selected_symbol(
    app_module, currency_label, expected_symbol
):
    monetary_columns = [
        "Debit",
        "Credit",
        "Running Balance",
        "Money In",
        "Money Out",
        "Amount",
        "VAT Amount",
        "Net Amount",
        "Gross Amount",
        "Current Year Debit",
        "Current Year Credit",
        "Prior Year Debit",
        "Prior Year Credit",
    ]
    assert [
        app_module.currency_aware_column_label(column, currency_label)
        for column in monetary_columns
    ] == [f"{column} ({expected_symbol})" for column in monetary_columns]
    assert app_module.currency_aware_column_label("Account", currency_label) == "Account"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1230, "1,230.00"),
        (0, "0.00"),
        (61.5, "61.50"),
        (-300, "-300.00"),
    ],
)
def test_monetary_display_uses_grouping_and_two_decimal_places(
    app_module, value, expected
):
    assert app_module.format_monetary_display(value) == expected


def test_monetary_column_config_keeps_currency_out_of_cell_format(app_module):
    config = app_module.monetary_column_config(
        ["Money In", "Debit", "Account"], "USD ($)"
    )

    assert config["Money In"]["label"] == "Money In ($)"
    assert config["Debit"]["label"] == "Debit ($)"
    assert config["Money In"]["type_config"]["format"] == "%,.2f"
    assert "Account" not in config

"""Excel Working Paper export smoke tests."""

from io import BytesIO

import pandas as pd
import pytest
from openpyxl import load_workbook

from modules.mapping import apply_exact_mappings
from tests.helpers import (
    CLIENT_SETUP,
    TRIAL_BALANCE_COLUMNS,
    make_client_mapping,
    make_global_mapping,
    standardise,
)


GLOBAL = make_global_mapping([
    ["Office Rent January", "1200.4", "Yes", ""],
    ["Zebra Hosting", "1200.10", "Yes", ""],
])

CLIENT = make_client_mapping([
    ["acme_ltd", "Zebra Hosting", "1200.1", "Yes", ""],
])

RAW = pd.DataFrame({
    "Date": ["2026-01-05", "2026-01-06"],
    "Details": ["Office Rent January", "Zebra Hosting"],
    "Amt": ["(1,000.00)", "-50.00"],
})


@pytest.fixture
def pipeline_output(app_module):
    tx = standardise(app_module, RAW)
    tx = apply_exact_mappings(tx, CLIENT_SETUP["client_id"], GLOBAL, CLIENT, app_module.WTB_MASTER)
    tx = app_module.apply_transaction_suggestions(tx)
    tx = app_module.apply_vat_rate_suggestions(tx, CLIENT_SETUP)
    tx = app_module.calculate_vat_amounts(tx)
    updated, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    tb = app_module.generate_trial_balance(gl)
    validation = app_module.validate_trial_balance(tb)
    return updated, journals, gl, tb, validation


def test_export_succeeds(app_module, pipeline_output, tmp_path, monkeypatch):
    updated, journals, gl, tb, validation = pipeline_output
    monkeypatch.setattr(app_module, "EXPORT_DIR", tmp_path)

    export_path = app_module.export_to_excel(
        updated, journals, gl, tb, validation, client_setup=CLIENT_SETUP
    )
    assert export_path.exists()
    assert export_path.parent == tmp_path


def test_workbook_opens_with_expected_sheets(app_module, pipeline_output, tmp_path, monkeypatch):
    updated, journals, gl, tb, validation = pipeline_output
    monkeypatch.setattr(app_module, "EXPORT_DIR", tmp_path)
    export_path = app_module.export_to_excel(
        updated, journals, gl, tb, validation, client_setup=CLIENT_SETUP
    )

    workbook = load_workbook(export_path)
    assert workbook.sheetnames == [
        "Summary",
        "Transactions",
        "Journal Entries",
        "General Ledger",
        "Trial Balance",
    ]


def test_export_contains_data_on_all_sheets(app_module, pipeline_output, tmp_path, monkeypatch):
    updated, journals, gl, tb, validation = pipeline_output
    monkeypatch.setattr(app_module, "EXPORT_DIR", tmp_path)
    export_path = app_module.export_to_excel(
        updated, journals, gl, tb, validation, client_setup=CLIENT_SETUP
    )

    workbook = load_workbook(export_path)
    assert workbook["Transactions"].max_row >= 3
    assert workbook["Journal Entries"].max_row >= 3
    assert workbook["General Ledger"].max_row >= 3
    assert workbook["Trial Balance"].max_row >= 2


def test_export_tb_column_order_and_mapped_accounts(app_module, pipeline_output, tmp_path, monkeypatch):
    updated, journals, gl, tb, validation = pipeline_output
    monkeypatch.setattr(app_module, "EXPORT_DIR", tmp_path)
    export_path = app_module.export_to_excel(
        updated, journals, gl, tb, validation, client_setup=CLIENT_SETUP
    )

    workbook = load_workbook(export_path)
    tx_headers = [cell.value for cell in workbook["Transactions"][1]]
    assert "Money In (€)" in tx_headers
    assert "Money Out (€)" in tx_headers
    assert "Amount (€)" in tx_headers
    assert "VAT Amount (€)" in tx_headers
    assert "Net Amount (€)" in tx_headers
    amount_column = tx_headers.index("Amount (€)") + 1
    assert (
        workbook["Transactions"].cell(row=2, column=amount_column).number_format
        == "#,##0.00"
    )
    account_col = tx_headers.index("Account") + 1
    exported_accounts = [
        workbook["Transactions"].cell(row=row, column=account_col).value
        for row in range(2, workbook["Transactions"].max_row + 1)
    ]
    assert "Professional Fees" in exported_accounts
    assert "Software Expense" in exported_accounts

    tb_headers = [cell.value for cell in workbook["Trial Balance"][1]]
    assert tb_headers == [
        app_module.currency_aware_column_label(column, CLIENT_SETUP["currency"])
        for column in TRIAL_BALANCE_COLUMNS
    ]

    tb_rows = {
        workbook["Trial Balance"].cell(row=row, column=2).value: workbook["Trial Balance"].cell(row=row, column=1).value
        for row in range(2, 2 + len(tb))
    }
    assert tb_rows.get("Professional Fees") == "1200.4"
    assert tb_rows.get("Software Expense") == "1200.1"


def test_draft_workbook_bytes_include_status_warning_and_numeric_values(
    app_module, pipeline_output
):
    updated, journals, gl, tb, validation = pipeline_output
    updated.loc[0, "Account"] = "Suspense"

    workbook_bytes = app_module.build_workbook_bytes(
        updated,
        journals,
        gl,
        tb,
        validation,
        CLIENT_SETUP,
        export_mode="draft",
    )

    assert workbook_bytes[:2] == b"PK"
    workbook = load_workbook(BytesIO(workbook_bytes), data_only=False)
    summary_values = [
        cell.value
        for row in workbook["Summary"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert "DRAFT" in summary_values
    assert any("Not audit-ready" in str(value) for value in summary_values)
    assert "Number of Unassigned / Suspense transactions" in summary_values
    assert 1 in summary_values
    transaction_headers = [cell.value for cell in workbook["Transactions"][1]]
    account_column = transaction_headers.index("Account") + 1
    assert workbook["Transactions"].cell(2, account_column).value == "Suspense"
    amount_column = transaction_headers.index("Amount (€)") + 1
    assert isinstance(workbook["Transactions"].cell(2, amount_column).value, (int, float))


def test_final_workbook_bytes_have_final_status_without_draft_warning(
    app_module, pipeline_output
):
    updated, journals, gl, tb, validation = pipeline_output
    workbook_bytes = app_module.build_workbook_bytes(
        updated,
        journals,
        gl,
        tb,
        validation,
        CLIENT_SETUP,
        export_mode="final",
    )

    workbook = load_workbook(BytesIO(workbook_bytes))
    summary_values = [
        cell.value
        for row in workbook["Summary"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert "FINAL" in summary_values
    assert not any("Not audit-ready" in str(value) for value in summary_values)
    assert set(["Summary", "Transactions", "Journal Entries", "General Ledger", "Trial Balance"]).issubset(workbook.sheetnames)


def test_export_filename_is_sanitized_and_mode_specific(app_module):
    generated_at = pd.Timestamp("2026-07-17 14:50:39").to_pydatetime()

    assert app_module.sanitized_export_filename(
        "draft", "ABC / Limited?", generated_at
    ) == "DRAFT_lucky_cookie_ABC_Limited_20260717_145039.xlsx"
    assert app_module.sanitized_export_filename(
        "final", "ABC / Limited?", generated_at
    ) == "FINAL_lucky_cookie_ABC_Limited_20260717_145039.xlsx"


@pytest.mark.parametrize(
    ("currency", "symbol"),
    [("EUR (€)", "€"), ("GBP (£)", "£"), ("USD ($)", "$")],
)
def test_browser_workbook_bytes_keep_currency_metadata(
    app_module, pipeline_output, currency, symbol
):
    updated, journals, gl, tb, validation = pipeline_output
    client_setup = {**CLIENT_SETUP, "currency": currency}
    workbook = load_workbook(
        BytesIO(
            app_module.build_workbook_bytes(
                updated, journals, gl, tb, validation, client_setup, export_mode="final"
            )
        )
    )

    summary_values = [
        cell.value
        for row in workbook["Summary"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert currency in summary_values
    assert f"Amount ({symbol})" in [cell.value for cell in workbook["Transactions"][1]]

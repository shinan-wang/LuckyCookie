"""Regression tests for Working Trial Balance generation."""

import pytest

from tests.helpers import TRIAL_BALANCE_COLUMNS, make_transactions


def test_tb_generated_from_gl(app_module, wtb_master):
    tx = make_transactions(app_module, [
        ("Receipt", 500.0, "Consulting Revenue"),
        ("Payment", -100.0, "Software Expense"),
    ])
    _, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    tb = app_module.generate_trial_balance(gl)
    assert len(tb) == 3


def test_tb_balances(app_module):
    tx = make_transactions(app_module, [
        ("Receipt", 500.0, "Consulting Revenue"),
        ("Payment", -100.0, "Software Expense"),
    ])
    _, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    tb = app_module.generate_trial_balance(gl)
    validation = app_module.validate_trial_balance(tb)
    assert validation["balanced"] == True


def test_tb_column_order_exact(app_module):
    tx = make_transactions(app_module, [("Receipt", 500.0, "Consulting Revenue")])
    _, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    tb = app_module.generate_trial_balance(gl)
    assert list(tb.columns) == TRIAL_BALANCE_COLUMNS


def test_tb_current_year_before_prior_year(app_module):
    tx = make_transactions(app_module, [("Receipt", 500.0, "Consulting Revenue")])
    _, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    tb = app_module.generate_trial_balance(gl)
    current_year = ["Current Year Debit", "Current Year Credit"]
    prior_year = ["Prior Year Debit", "Prior Year Credit"]
    assert tb.columns.tolist().index(current_year[0]) < tb.columns.tolist().index(prior_year[0])
    assert tb.columns.tolist().index(current_year[1]) < tb.columns.tolist().index(prior_year[1])


def test_tb_wtb_codes_and_classifications(app_module):
    tx = make_transactions(app_module, [
        ("Receipt", 500.0, "Consulting Revenue"),
        ("Payment", -100.0, "Software Expense"),
    ])
    _, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    tb = app_module.generate_trial_balance(gl)
    by_name = tb.set_index("Account Name")
    assert by_name.loc["Consulting Revenue", "Code"] == "1000.1"
    assert by_name.loc["Consulting Revenue", "P&L / Balance Sheet"] == "Profit & Loss"
    assert by_name.loc["Bank", "Code"] == "2200.1"
    assert by_name.loc["Bank", "P&L / Balance Sheet"] == "Balance Sheet"


def test_unknown_gl_account_fails_clearly(app_module):
    tx = make_transactions(app_module, [("Receipt", 500.0, "Mystery Account")])
    _, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    with pytest.raises(ValueError, match="Mystery Account"):
        app_module.generate_trial_balance(gl)


def test_tb_sorting_by_wtb_code(app_module):
    tx = make_transactions(app_module, [
        ("Receipt", 500.0, "Consulting Revenue"),
        ("Payment", -100.0, "Software Expense"),
    ])
    _, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    tb = app_module.generate_trial_balance(gl)
    assert list(tb["Code"]) == sorted(tb["Code"], key=app_module.trial_balance_code_sort_key)

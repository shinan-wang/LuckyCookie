"""Regression tests for General Ledger generation."""

from tests.helpers import make_transactions


def test_gl_generated_from_journal_entries_only(app_module):
    tx = make_transactions(app_module, [
        ("Receipt", 500.0, "Consulting Revenue"),
        ("Payment", -100.0, "Software Expense"),
    ])
    _, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    assert len(gl) == 4
    assert set(gl["Account"]) == {"Bank", "Consulting Revenue", "Software Expense"}


def test_gl_preserves_debit_and_credit_amounts(app_module):
    tx = make_transactions(app_module, [("Receipt", 500.0, "Consulting Revenue")])
    _, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    bank = gl[gl["Account"] == "Bank"].iloc[0]
    revenue = gl[gl["Account"] == "Consulting Revenue"].iloc[0]
    assert bank["Debit"] == 500.0 and bank["Credit"] == 0.0
    assert revenue["Credit"] == 500.0 and revenue["Debit"] == 0.0


def test_gl_running_balance(app_module):
    tx = make_transactions(app_module, [
        ("Payment one", -100.0, "Software Expense"),
        ("Payment two", -50.0, "Software Expense"),
    ])
    _, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    expense_lines = gl[gl["Account"] == "Software Expense"].reset_index(drop=True)
    assert expense_lines["Running Balance"].tolist() == [100.0, 150.0]


def test_gl_preserves_transaction_and_entry_lineage(app_module):
    tx = make_transactions(app_module, [("Receipt", 500.0, "Consulting Revenue")])
    _, journals = app_module.generate_journal_entries(tx)
    gl = app_module.generate_general_ledger(journals)
    assert gl["Transaction ID"].iloc[0] == "TX000001"
    assert gl["Entry No."].iloc[0] == 1
    assert set(gl["Transaction ID"]) == {"TX000001"}
    assert set(gl["Entry No."]) == {1}

"""Regression tests for Journal Entry generation."""

import pandas as pd

from tests.helpers import make_transactions


def test_receipt_produces_two_lines(app_module):
    tx = make_transactions(app_module, [("Consulting invoice", 2000.0, "Consulting Revenue")])
    _, journals = app_module.generate_journal_entries(tx)
    assert len(journals) == 2
    assert journals["Entry No."].nunique() == 1


def test_receipt_dr_bank_cr_account(app_module):
    tx = make_transactions(app_module, [("Consulting invoice", 2000.0, "Consulting Revenue")])
    _, journals = app_module.generate_journal_entries(tx)
    lines = journals.sort_values("Account", ascending=False)
    bank = lines[lines["Account"] == "Bank"].iloc[0]
    account = lines[lines["Account"] == "Consulting Revenue"].iloc[0]
    assert bank["Debit"] == 2000.0 and bank["Credit"] == ""
    assert account["Credit"] == 2000.0 and account["Debit"] == ""


def test_payment_produces_two_lines(app_module):
    tx = make_transactions(app_module, [("Office rent", -1000.0, "Office Rent")])
    _, journals = app_module.generate_journal_entries(tx)
    assert len(journals) == 2
    assert journals["Entry No."].nunique() == 1


def test_payment_dr_account_cr_bank(app_module):
    tx = make_transactions(app_module, [("Office rent", -1000.0, "Office Rent")])
    _, journals = app_module.generate_journal_entries(tx)
    account = journals[journals["Account"] == "Office Rent"].iloc[0]
    bank = journals[journals["Account"] == "Bank"].iloc[0]
    assert account["Debit"] == 1000.0 and account["Credit"] == ""
    assert bank["Credit"] == 1000.0 and bank["Debit"] == ""


def test_journals_remain_gross_only(app_module):
    tx = make_transactions(app_module, [("Consulting invoice", 1230.0, "Consulting Revenue")])
    tx["VAT Rate"] = "23%"
    updated, journals = app_module.generate_journal_entries(tx)
    assert journals["VAT Amount"].eq("").all()
    assert updated["VAT Amount"].iloc[0] > 0


def test_zero_amount_creates_no_journal_lines_and_is_marked(app_module):
    tx = make_transactions(app_module, [("Zero fee", 0.0, "Bank Charges")])
    updated, journals = app_module.generate_journal_entries(tx)
    assert len(journals) == 0
    assert updated["Notes"].iloc[0] == app_module.NOTE_SKIPPED_ZERO_AMOUNT


def test_unparseable_flagged_amount_creates_no_journal_lines(app_module):
    tx = make_transactions(app_module, [("Broken amount", 0.0, "Suspense")])
    tx.at[tx.index[0], "Notes"] = (
        f"{app_module.NOTE_UNPARSEABLE_AMOUNT} '12x.z' in Amount column — treated as 0.00"
    )
    updated, journals = app_module.generate_journal_entries(tx)
    assert len(journals) == 0
    assert app_module.NOTE_SKIPPED_UNPARSEABLE_AMOUNT in updated["Notes"].iloc[0]
    assert app_module.NOTE_SKIPPED_ZERO_AMOUNT not in updated["Notes"].iloc[0]


def test_regenerated_journals_do_not_duplicate_skip_notes(app_module):
    tx = make_transactions(app_module, [("Zero fee", 0.0, "Bank Charges")])
    updated_once, _ = app_module.generate_journal_entries(tx)
    updated_twice, _ = app_module.generate_journal_entries(updated_once)
    assert updated_twice["Notes"].iloc[0] == app_module.NOTE_SKIPPED_ZERO_AMOUNT
    assert updated_twice["Notes"].iloc[0].count(app_module.NOTE_SKIPPED_ZERO_AMOUNT) == 1

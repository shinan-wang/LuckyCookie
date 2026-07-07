"""End-to-end mapping + accounting integration regression."""

import pandas as pd

from modules.mapping import (
    RULE_APPLIED_CLIENT_MAPPING,
    RULE_APPLIED_GLOBAL_MAPPING,
    apply_exact_mappings,
)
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
    ["Upwork Consulting Invoice", "1000.2", "Yes", ""],
])

CLIENT = make_client_mapping([
    ["acme_ltd", "Zebra Hosting", "1200.1", "Yes", ""],
    ["acme_ltd", "Upwork Consulting Invoice", "1000.1", "Yes", ""],
])

RAW = pd.DataFrame({
    "Date": ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08", "2026-01-09"],
    "Details": [
        "Office Rent January",
        "Zebra Hosting",
        "Consulting invoice 42",
        "Completely Random Thing",
        "Client payment received",
    ],
    "Amt": ["(1,000.00)", "-50.00", "2000.00 CR", "12x.z", "500.00"],
})


def run_apply_column_mapping_pipeline(app_module):
    issues = app_module.detect_unparseable_amounts(RAW, {"Amount": "Amt"})
    tx = standardise(app_module, RAW)
    tx = app_module.flag_unparseable_amount_rows(tx, issues)
    tx = apply_exact_mappings(tx, CLIENT_SETUP["client_id"], GLOBAL, CLIENT, app_module.WTB_MASTER)
    tx = app_module.apply_transaction_suggestions(tx)
    tx = app_module.apply_vat_rate_suggestions(tx, CLIENT_SETUP)
    return app_module.calculate_vat_amounts(tx), issues


def test_client_mapping_precedence(app_module):
    final, _ = run_apply_column_mapping_pipeline(app_module)
    assert final["Account"].iloc[1] == "Software Expense"
    assert final["Rule Applied"].iloc[1] == RULE_APPLIED_CLIENT_MAPPING


def test_global_mapping_applied(app_module):
    final, _ = run_apply_column_mapping_pipeline(app_module)
    assert final["Account"].iloc[0] == "Professional Fees"
    assert final["Rule Applied"].iloc[0] == RULE_APPLIED_GLOBAL_MAPPING


def test_keyword_fallback(app_module):
    final, _ = run_apply_column_mapping_pipeline(app_module)
    assert final["Account"].iloc[2] == "Consulting Revenue"
    assert final["Rule Applied"].iloc[2] == "Yes"


def test_suspense_fallback(app_module):
    final, _ = run_apply_column_mapping_pipeline(app_module)
    assert final["Account"].iloc[3] == "Suspense"
    assert final["Rule Applied"].iloc[3] == "Yes"
    assert final["Review Status"].iloc[3] == app_module.NEEDS_REVIEW


def test_rule_applied_visibility(app_module):
    final, _ = run_apply_column_mapping_pipeline(app_module)
    assert set(final["Rule Applied"]) >= {
        RULE_APPLIED_CLIENT_MAPPING,
        RULE_APPLIED_GLOBAL_MAPPING,
        "Yes",
    }


def test_manual_account_preservation_on_rerun(app_module):
    final, _ = run_apply_column_mapping_pipeline(app_module)
    manual = final.copy()
    manual.at[manual.index[0], "Account"] = "Owner Drawings"
    rerun = app_module.apply_transaction_suggestions(manual)
    assert rerun["Account"].iloc[0] == "Owner Drawings"


def test_balanced_tb_end_to_end(app_module):
    final, _ = run_apply_column_mapping_pipeline(app_module)
    updated, journals = app_module.generate_journal_entries(final)
    gl = app_module.generate_general_ledger(journals)
    tb = app_module.generate_trial_balance(gl)
    validation = app_module.validate_trial_balance(tb)
    assert validation["balanced"] == True
    assert list(tb.columns) == TRIAL_BALANCE_COLUMNS


def test_unparseable_amount_detected_in_pipeline(app_module):
    _, issues = run_apply_column_mapping_pipeline(app_module)
    assert len(issues) == 1
    assert issues[0]["value"] == "12x.z"

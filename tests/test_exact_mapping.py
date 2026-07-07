"""Regression tests for the exact Mapping Engine."""

import pandas as pd
import pytest

from modules.mapping import (
    RULE_APPLIED_CLIENT_MAPPING,
    RULE_APPLIED_GLOBAL_MAPPING,
    apply_exact_mappings,
    normalize_description,
)
from tests.helpers import make_client_mapping, make_global_mapping


GLOBAL = make_global_mapping([
    ["Office Rent January", "1200.4", "Yes", ""],
    ["Zebra Hosting", "1200.10", "Yes", ""],
    ["A.B.C. Ltd", "1200.4", "Yes", ""],
    ["Old Vendor Payment", "1200.2", "No", ""],
])

CLIENT = make_client_mapping([
    ["acme_ltd", "Zebra Hosting", "1200.1", "Yes", ""],
    ["acme_ltd", "Legacy Rent Payment", "1200.3", "No", ""],
])


def make_tx(descriptions):
    return pd.DataFrame({
        "Transaction ID": [f"TX{i:06d}" for i in range(1, len(descriptions) + 1)],
        "Description": descriptions,
        "Account": [""] * len(descriptions),
        "Rule Applied": ["No"] * len(descriptions),
    })


def test_client_mapping_exact_match(wtb_master):
    tx = make_tx(["Zebra Hosting"])
    result = apply_exact_mappings(tx, "acme_ltd", GLOBAL, CLIENT, wtb_master)
    assert result["Account"].iloc[0] == "Software Expense"
    assert result["Rule Applied"].iloc[0] == RULE_APPLIED_CLIENT_MAPPING


def test_global_mapping_exact_match(wtb_master):
    tx = make_tx(["Office Rent January"])
    result = apply_exact_mappings(tx, "acme_ltd", GLOBAL, CLIENT, wtb_master)
    assert result["Account"].iloc[0] == "Professional Fees"
    assert result["Rule Applied"].iloc[0] == RULE_APPLIED_GLOBAL_MAPPING


def test_client_mapping_precedence(wtb_master):
    tx = make_tx(["Zebra Hosting"])
    result = apply_exact_mappings(tx, "acme_ltd", GLOBAL, CLIENT, wtb_master)
    assert result["Account"].iloc[0] == "Software Expense"
    assert result["Rule Applied"].iloc[0] == RULE_APPLIED_CLIENT_MAPPING


def test_inactive_mappings_ignored(wtb_master):
    tx = make_tx(["Old Vendor Payment", "Legacy Rent Payment"])
    result = apply_exact_mappings(tx, "acme_ltd", GLOBAL, CLIENT, wtb_master)
    assert list(result["Account"]) == ["", ""]


def test_unmatched_rows_remain_blank(wtb_master):
    tx = make_tx(["Unknown Vendor XYZ"])
    result = apply_exact_mappings(tx, "acme_ltd", GLOBAL, CLIENT, wtb_master)
    assert result["Account"].iloc[0] == ""
    assert result["Rule Applied"].iloc[0] == "No"


def test_existing_account_preserved(wtb_master):
    tx = make_tx(["Zebra Hosting"])
    tx.at[tx.index[0], "Account"] = "Owner Drawings"
    tx.at[tx.index[0], "Rule Applied"] = "No"
    snapshot = tx.copy()
    result = apply_exact_mappings(tx, "acme_ltd", GLOBAL, CLIENT, wtb_master)
    assert result["Account"].iloc[0] == "Owner Drawings"
    assert result["Rule Applied"].iloc[0] == "No"
    assert tx.equals(snapshot)


def test_normalization_whitespace_and_case(wtb_master):
    tx = make_tx(["  office   rent   january "])
    result = apply_exact_mappings(tx, "acme_ltd", GLOBAL, CLIENT, wtb_master)
    assert result["Account"].iloc[0] == "Professional Fees"


def test_punctuation_remains_significant(wtb_master):
    tx = make_tx(["ABC Ltd", "A.B.C. Ltd"])
    result = apply_exact_mappings(tx, "acme_ltd", GLOBAL, CLIENT, wtb_master)
    assert result["Account"].iloc[0] == ""
    assert result["Account"].iloc[1] == "Professional Fees"


def test_invalid_client_id_rejected(wtb_master):
    tx = make_tx(["Zebra Hosting"])
    with pytest.raises(ValueError, match="Invalid client_id"):
        apply_exact_mappings(tx, "Acme Ltd", GLOBAL, CLIENT, wtb_master)


def test_input_dataframe_not_mutated(wtb_master):
    tx = make_tx(["Office Rent January", "Zebra Hosting"])
    snapshot = tx.copy(deep=True)
    apply_exact_mappings(tx, "acme_ltd", GLOBAL, CLIENT, wtb_master)
    assert tx.equals(snapshot)


def test_schema_order_ids_and_descriptions_preserved(wtb_master):
    tx = make_tx(["Office Rent January", "Zebra Hosting"])
    snapshot = tx.copy()
    result = apply_exact_mappings(tx, "acme_ltd", GLOBAL, CLIENT, wtb_master)
    assert list(result.columns) == list(snapshot.columns)
    assert list(result["Transaction ID"]) == list(snapshot["Transaction ID"])
    assert list(result["Description"]) == list(snapshot["Description"])


def test_normalize_description_contract():
    assert normalize_description("  stripe   payout  ") == "STRIPE PAYOUT"
    assert normalize_description("A.B.C. - Ltd,  Inc!") == "A.B.C. - LTD, INC!"

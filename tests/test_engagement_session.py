"""Regression tests for Streamlit engagement session helpers."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from modules.engagement import load_engagement, save_engagement
from tests.helpers import CLIENT_SETUP, make_transactions


def make_loaded_snapshot(app_module, tmp_path):
    client_setup = {
        **CLIENT_SETUP,
        "period_start": date(2025, 1, 1),
        "period_end": date(2025, 12, 31),
    }
    transactions = make_transactions(
        app_module,
        [
            ("Consulting invoice 42", 1500.50, "Consulting Revenue"),
            ("Office Rent January", -1000.0, "Owner Drawings"),
        ],
    )
    transactions.loc[0, "Rule Applied"] = "Global Mapping"
    transactions.loc[0, "Review Status"] = "Reviewed"
    transactions.loc[0, "Notes"] = "Keep this note"
    transactions.loc[1, "Rule Applied"] = "Yes"
    transactions.loc[1, "Review Status"] = "Needs Review"
    transactions.loc[1, "Notes"] = ""

    storage_root = tmp_path / "engagements"
    key = save_engagement(
        client_setup,
        transactions,
        manual_vat_transaction_ids=["TX000001"],
        storage_root=storage_root,
    )
    return storage_root, key, client_setup, transactions


def test_normalize_client_setup_dates(app_module):
    setup = app_module.normalize_client_setup_dates(
        {"period_start": "2025-01-01", "period_end": "2025-12-31"}
    )
    assert setup["period_start"] == date(2025, 1, 1)
    assert setup["period_end"] == date(2025, 12, 31)


def test_build_engagement_display_label(app_module):
    label = app_module.build_engagement_display_label(
        {
            "client_company_name": "Acme Ltd",
            "client_id": "acme_ltd",
            "period_start": "2025-01-01",
            "period_end": "2025-12-31",
            "saved_at": "2026-01-01T12:00:00+00:00",
        }
    )
    assert "Acme Ltd" in label
    assert "acme_ltd" in label
    assert "2025-01-01 to 2025-12-31" in label
    assert "saved 2026-01-01T12:00:00+00:00" in label


def test_can_save_engagement_requires_valid_client_and_transactions(app_module):
    assert app_module.can_save_engagement({"client_id": ""}, None) is not None
    assert (
        app_module.can_save_engagement(
            {"client_id": "acme_ltd", "period_start": date(2025, 1, 1), "period_end": date(2025, 12, 31)},
            None,
        )
        is not None
    )


def test_engagement_identity_changed(app_module):
    session = {"active_engagement_key": "acme_ltd_20250101_20251231"}
    unchanged = {
        "client_id": "acme_ltd",
        "period_start": date(2025, 1, 1),
        "period_end": date(2025, 12, 31),
    }
    changed = {
        "client_id": "other_client",
        "period_start": date(2025, 1, 1),
        "period_end": date(2025, 12, 31),
    }

    assert app_module.engagement_identity_changed(session, unchanged) is False
    assert app_module.engagement_identity_changed(session, changed) is True


def test_apply_loaded_engagement_to_session_clears_derived_state(app_module, tmp_path):
    storage_root, key, client_setup, transactions = make_loaded_snapshot(app_module, tmp_path)
    loaded = load_engagement(key, storage_root=storage_root)

    session = {
        "client_setup": {},
        "raw_data": pd.DataFrame({"A": [1]}),
        "uploaded_filename": "bank.csv",
        "standardised_transactions": None,
        "manual_vat_transaction_ids": [],
        "journal_entries": pd.DataFrame({"Entry No.": [1]}),
        "general_ledger": pd.DataFrame({"Account": ["Bank"]}),
        "trial_balance": pd.DataFrame({"Code": ["2200.1"]}),
        "trial_balance_validation": {"balanced": True},
        "active_engagement_key": None,
        "engagement_overwrite_key": "pending",
        "confirm_new_engagement": True,
    }

    app_module.apply_loaded_engagement_to_session(session, loaded)

    assert "raw_data" not in session
    assert "uploaded_filename" not in session
    assert session["journal_entries"] is None
    assert session["general_ledger"] is None
    assert session["trial_balance"] is None
    assert session["trial_balance_validation"] is None
    assert session["active_engagement_key"] == key
    assert session["engagement_overwrite_key"] is None
    assert session["confirm_new_engagement"] is False
    assert session["client_setup"]["period_start"] == date(2025, 1, 1)
    assert session["manual_vat_transaction_ids"] == ["TX000001"]


def test_apply_loaded_engagement_preserves_review_fields(app_module, tmp_path):
    storage_root, key, _, _ = make_loaded_snapshot(app_module, tmp_path)
    loaded = load_engagement(key, storage_root=storage_root)
    session = {"client_setup": {}}

    app_module.apply_loaded_engagement_to_session(session, loaded)
    round_tripped = session["standardised_transactions"]

    assert list(round_tripped.columns) == app_module.STANDARD_COLUMNS
    assert round_tripped.loc[0, "Account"] == "Consulting Revenue"
    assert round_tripped.loc[1, "Account"] == "Owner Drawings"
    assert round_tripped.loc[0, "Rule Applied"] == "Global Mapping"
    assert round_tripped.loc[1, "Review Status"] == "Needs Review"
    assert round_tripped.loc[0, "Notes"] == "Keep this note"


def test_reset_session_for_new_engagement_clears_work_but_not_saved_files(
    app_module,
    tmp_path,
):
    storage_root, key, client_setup, transactions = make_loaded_snapshot(app_module, tmp_path)
    session = {
        "client_setup": client_setup,
        "standardised_transactions": transactions,
        "manual_vat_transaction_ids": ["TX000001"],
        "raw_data": pd.DataFrame({"A": [1]}),
        "uploaded_filename": "bank.csv",
        "journal_entries": pd.DataFrame({"Entry No.": [1]}),
        "general_ledger": pd.DataFrame({"Account": ["Bank"]}),
        "trial_balance": pd.DataFrame({"Code": ["2200.1"]}),
        "trial_balance_validation": {"balanced": True},
        "active_engagement_key": key,
        "engagement_overwrite_key": "pending",
        "confirm_new_engagement": True,
    }

    app_module.reset_session_for_new_engagement(session)

    assert session["client_setup"] == {}
    assert session["standardised_transactions"] is None
    assert session["manual_vat_transaction_ids"] == []
    assert "raw_data" not in session
    assert session["journal_entries"] is None
    assert session["active_engagement_key"] is None
    assert app_module.engagement_snapshot_exists(key, storage_root=storage_root) is True


def test_save_load_round_trip_through_session_helpers(app_module, tmp_path):
    client_setup = {
        **CLIENT_SETUP,
        "period_start": date(2025, 1, 1),
        "period_end": date(2025, 12, 31),
    }
    transactions = make_transactions(
        app_module,
        [("Manual account row", 250.0, "Software Expense")],
    )
    transactions.loc[0, "Rule Applied"] = "No"
    transactions.loc[0, "Review Status"] = "Approved"

    storage_root = tmp_path / "engagements"
    key = save_engagement(
        client_setup,
        transactions,
        manual_vat_transaction_ids=["TX000001"],
        storage_root=storage_root,
    )
    loaded = load_engagement(key, storage_root=storage_root)
    session = {"client_setup": {}}
    app_module.apply_loaded_engagement_to_session(session, loaded)

    assert session["client_setup"]["client_id"] == "acme_ltd"
    assert session["standardised_transactions"].loc[0, "Account"] == "Software Expense"
    assert session["standardised_transactions"].loc[0, "Rule Applied"] == "No"
    assert session["manual_vat_transaction_ids"] == ["TX000001"]


def test_engagement_snapshot_exists(app_module, tmp_path):
    storage_root, key, client_setup, transactions = make_loaded_snapshot(app_module, tmp_path)
    assert app_module.engagement_snapshot_exists(key, storage_root=storage_root) is True
    assert app_module.engagement_snapshot_exists("missing_client_20250101_20251231") is False

    with pytest.raises(ValueError):
        app_module.engagement_snapshot_exists("../unsafe_20250101_20251231")

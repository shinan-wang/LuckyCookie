"""Regression tests for engagement persistence."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from modules.engagement import (
    MANIFEST_FILENAME,
    STANDARD_COLUMNS,
    build_engagement_key,
    delete_engagement,
    list_engagements,
    load_engagement,
    resolve_engagement_dir,
    save_engagement,
    validate_engagement_key,
)
from tests.helpers import CLIENT_SETUP


def assert_standard_columns_match_app(app_module) -> None:
    assert STANDARD_COLUMNS == app_module.STANDARD_COLUMNS


def make_client_setup(**overrides) -> dict:
    setup = dict(CLIENT_SETUP)
    setup["period_start"] = date(2025, 1, 1)
    setup["period_end"] = date(2025, 12, 31)
    setup.update(overrides)
    return setup


def make_transactions(app_module, rows: list[dict] | None = None) -> pd.DataFrame:
    if rows is None:
        rows = [
            {
                "Transaction ID": "TX000001",
                "Date": "2025-03-15",
                "Vendor / Customer": "Stripe",
                "Description": "Consulting invoice 42",
                "Invoice Number": "INV-001",
                "Reference": "REF-001",
                "Money In": 0.0,
                "Money Out": 0.0,
                "Amount": 1500.50,
                "Bank Balance": 10250.75,
                "Currency": "EUR (€)",
                "Exchange Rate": "",
                "Transaction Type": "Income",
                "Account": "Consulting Revenue",
                "VAT Jurisdiction": "Ireland",
                "VAT Rate": "23%",
                "VAT Amount": 280.59,
                "Net Amount": 1219.91,
                "Debit Account": "",
                "Credit Account": "",
                "Review Status": "Reviewed",
                "Rule Applied": "Global Mapping",
                "Notes": "Client payment received",
            },
            {
                "Transaction ID": "TX000002",
                "Date": "2025-04-01",
                "Vendor / Customer": "",
                "Description": "Office Rent January",
                "Invoice Number": "",
                "Reference": "",
                "Money In": 0.0,
                "Money Out": 1000.0,
                "Amount": -1000.0,
                "Bank Balance": "",
                "Currency": "EUR (€)",
                "Exchange Rate": 1.0,
                "Transaction Type": "Expense",
                "Account": "Professional Fees",
                "VAT Jurisdiction": "Ireland",
                "VAT Rate": "23%",
                "VAT Amount": 187.0,
                "Net Amount": 813.0,
                "Debit Account": "",
                "Credit Account": "",
                "Review Status": "Needs Review",
                "Rule Applied": "Yes",
                "Notes": "",
            },
        ]

    frame = pd.DataFrame(rows)
    return frame.reindex(columns=app_module.STANDARD_COLUMNS)


def test_standard_columns_match_app(app_module):
    assert_standard_columns_match_app(app_module)


def test_build_engagement_key_happy_path():
    key = build_engagement_key("acme_ltd", date(2025, 1, 1), date(2025, 12, 31))
    assert key == "acme_ltd_20250101_20251231"


def test_build_engagement_key_accepts_iso_strings():
    key = build_engagement_key("acme_ltd", "2025-01-01", "2025-12-31")
    assert key == "acme_ltd_20250101_20251231"


@pytest.mark.parametrize(
    "client_id",
    ["", "Acme Ltd", "foo/bar", "../escape", "bad id"],
)
def test_invalid_client_id_rejected(client_id):
    with pytest.raises(ValueError, match="Client ID"):
        build_engagement_key(client_id, date(2025, 1, 1), date(2025, 12, 31))


@pytest.mark.parametrize("bad_date", ["not-a-date", "2025-13-40", 12345])
def test_invalid_dates_rejected(bad_date):
    with pytest.raises(ValueError, match="period_"):
        build_engagement_key("acme_ltd", bad_date, date(2025, 12, 31))


def test_path_traversal_rejected():
    with pytest.raises(ValueError, match="Unsafe|Invalid engagement key"):
        validate_engagement_key("../acme_ltd_20250101_20251231")

    with pytest.raises(ValueError, match="Unsafe|Invalid engagement key"):
        validate_engagement_key("acme_ltd/../../etc_20250101_20251231")


def test_resolve_engagement_dir_stays_under_root(tmp_path):
    root = tmp_path / "engagements"
    target = resolve_engagement_dir("acme_ltd_20250101_20251231", root)
    assert target == (root / "acme_ltd_20250101_20251231").resolve()
    assert root.resolve() in target.parents


def test_save_creates_all_four_files(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    client_setup = make_client_setup()
    transactions = make_transactions(app_module)
    vat_ids = ["TX000001"]

    key = save_engagement(
        client_setup,
        transactions,
        manual_vat_transaction_ids=vat_ids,
        storage_root=storage_root,
    )

    engagement_dir = storage_root / key
    assert (engagement_dir / "manifest.json").exists()
    assert (engagement_dir / "client_setup.json").exists()
    assert (engagement_dir / "transactions.csv").exists()
    assert (engagement_dir / "manual_vat_transaction_ids.json").exists()


def test_load_returns_expected_payload(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    client_setup = make_client_setup()
    transactions = make_transactions(app_module)
    vat_ids = ["TX000001", "TX000002"]

    key = save_engagement(
        client_setup,
        transactions,
        manual_vat_transaction_ids=vat_ids,
        storage_root=storage_root,
    )

    loaded = load_engagement(key, storage_root=storage_root)

    assert loaded["manifest"]["engagement_key"] == key
    assert loaded["client_setup"]["client_id"] == "acme_ltd"
    assert loaded["client_setup"]["period_start"] == "2025-01-01"
    assert loaded["client_setup"]["period_end"] == "2025-12-31"
    assert list(loaded["transactions"].columns) == STANDARD_COLUMNS
    assert loaded["manual_vat_transaction_ids"] == vat_ids


def test_round_trip_preserves_all_standard_columns(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    client_setup = make_client_setup()
    transactions = make_transactions(app_module)

    key = save_engagement(client_setup, transactions, storage_root=storage_root)
    loaded = load_engagement(key, storage_root=storage_root)

    assert list(loaded["transactions"].columns) == STANDARD_COLUMNS
    assert list(loaded["transactions"].columns) == list(transactions.columns)


def test_transaction_id_remains_string(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    transactions = make_transactions(app_module)
    transactions.loc[0, "Transaction ID"] = "TX000001"

    key = save_engagement(make_client_setup(), transactions, storage_root=storage_root)
    loaded = load_engagement(key, storage_root=storage_root)

    transaction_ids = loaded["transactions"]["Transaction ID"]
    assert all(isinstance(value, str) for value in transaction_ids)
    assert transaction_ids.tolist() == ["TX000001", "TX000002"]


def test_review_fields_preserved(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    transactions = make_transactions(app_module)

    key = save_engagement(make_client_setup(), transactions, storage_root=storage_root)
    loaded = load_engagement(key, storage_root=storage_root)
    round_tripped = loaded["transactions"]

    assert round_tripped.loc[0, "Notes"] == "Client payment received"
    assert round_tripped.loc[0, "Rule Applied"] == "Global Mapping"
    assert round_tripped.loc[0, "Review Status"] == "Reviewed"
    assert round_tripped.loc[1, "Review Status"] == "Needs Review"
    assert round_tripped.loc[1, "Rule Applied"] == "Yes"
    assert round_tripped.loc[1, "Notes"] == ""


def test_numeric_amount_fields_preserved(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    transactions = make_transactions(app_module)

    key = save_engagement(make_client_setup(), transactions, storage_root=storage_root)
    loaded = load_engagement(key, storage_root=storage_root)
    round_tripped = loaded["transactions"]

    assert round_tripped.loc[0, "Amount"] == pytest.approx(1500.50)
    assert round_tripped.loc[0, "VAT Amount"] == pytest.approx(280.59)
    assert round_tripped.loc[0, "Net Amount"] == pytest.approx(1219.91)
    assert round_tripped.loc[0, "Bank Balance"] == pytest.approx(10250.75)
    assert round_tripped.loc[1, "Amount"] == pytest.approx(-1000.0)
    assert pd.isna(round_tripped.loc[1, "Bank Balance"])


def test_description_preserved(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    transactions = make_transactions(app_module)
    transactions.loc[0, "Description"] = "Raw Description with punctuation: 100% OK"

    key = save_engagement(make_client_setup(), transactions, storage_root=storage_root)
    loaded = load_engagement(key, storage_root=storage_root)

    assert (
        loaded["transactions"].loc[0, "Description"]
        == "Raw Description with punctuation: 100% OK"
    )


def test_account_values_preserved(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    transactions = make_transactions(app_module)

    key = save_engagement(make_client_setup(), transactions, storage_root=storage_root)
    loaded = load_engagement(key, storage_root=storage_root)

    assert loaded["transactions"].loc[0, "Account"] == "Consulting Revenue"
    assert loaded["transactions"].loc[1, "Account"] == "Professional Fees"


def test_save_overwrite_updates_existing_engagement(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    client_setup = make_client_setup()
    first_transactions = make_transactions(app_module).head(1)
    second_transactions = make_transactions(app_module)

    key = save_engagement(client_setup, first_transactions, storage_root=storage_root)
    first_saved_at = json.loads(
        (storage_root / key / MANIFEST_FILENAME).read_text(encoding="utf-8")
    )["saved_at"]

    key_again = save_engagement(client_setup, second_transactions, storage_root=storage_root)
    assert key_again == key

    loaded = load_engagement(key, storage_root=storage_root)
    second_saved_at = loaded["manifest"]["saved_at"]

    assert len(loaded["transactions"]) == 2
    assert second_saved_at >= first_saved_at


def test_list_engagements_sorted_by_saved_at_desc(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    transactions = make_transactions(app_module)

    older_key = save_engagement(
        make_client_setup(client_id="older_client"),
        transactions,
        storage_root=storage_root,
    )
    newer_key = save_engagement(
        make_client_setup(client_id="newer_client"),
        transactions,
        storage_root=storage_root,
    )

    older_manifest_path = storage_root / older_key / MANIFEST_FILENAME
    newer_manifest_path = storage_root / newer_key / MANIFEST_FILENAME

    older_manifest = json.loads(older_manifest_path.read_text(encoding="utf-8"))
    newer_manifest = json.loads(newer_manifest_path.read_text(encoding="utf-8"))

    older_time = datetime(2025, 1, 1, tzinfo=timezone.utc)
    newer_time = older_time + timedelta(days=1)
    older_manifest["saved_at"] = older_time.isoformat()
    newer_manifest["saved_at"] = newer_time.isoformat()

    older_manifest_path.write_text(json.dumps(older_manifest, indent=2), encoding="utf-8")
    newer_manifest_path.write_text(json.dumps(newer_manifest, indent=2), encoding="utf-8")

    records = list_engagements(storage_root=storage_root)

    assert [record["engagement_key"] for record in records] == [newer_key, older_key]


def test_list_engagements_ignores_folders_without_manifest(tmp_path):
    storage_root = tmp_path / "engagements"
    storage_root.mkdir(parents=True)
    (storage_root / "empty_folder").mkdir()

    assert list_engagements(storage_root=storage_root) == []


def test_missing_manifest_rejected(tmp_path):
    storage_root = tmp_path / "engagements"
    key = "acme_ltd_20250101_20251231"
    (storage_root / key).mkdir(parents=True)

    with pytest.raises(FileNotFoundError, match="missing manifest.json"):
        load_engagement(key, storage_root=storage_root)


def test_invalid_schema_version_rejected(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    key = save_engagement(
        make_client_setup(),
        make_transactions(app_module),
        storage_root=storage_root,
    )

    manifest_path = storage_root / key / MANIFEST_FILENAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["schema_version"] = 99
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    with pytest.raises(ValueError, match="Unsupported engagement schema version"):
        load_engagement(key, storage_root=storage_root)


def test_transaction_schema_mismatch_rejected(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    key = save_engagement(
        make_client_setup(),
        make_transactions(app_module),
        storage_root=storage_root,
    )

    csv_path = storage_root / key / "transactions.csv"
    frame = pd.read_csv(csv_path)
    frame = frame.rename(columns={"Description": "Bad Description"})
    frame.to_csv(csv_path, index=False)

    with pytest.raises(ValueError, match="exactly match STANDARD_COLUMNS"):
        load_engagement(key, storage_root=storage_root)


def test_save_rejects_transaction_schema_mismatch(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    bad_frame = make_transactions(app_module).drop(columns=["Notes"])

    with pytest.raises(ValueError, match="exactly match STANDARD_COLUMNS"):
        save_engagement(make_client_setup(), bad_frame, storage_root=storage_root)


def test_manifest_client_setup_mismatch_rejected(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    key = save_engagement(
        make_client_setup(),
        make_transactions(app_module),
        storage_root=storage_root,
    )

    setup_path = storage_root / key / "client_setup.json"
    client_setup = json.loads(setup_path.read_text(encoding="utf-8"))
    client_setup["client_id"] = "other_client"
    setup_path.write_text(json.dumps(client_setup, indent=2), encoding="utf-8")

    with pytest.raises(ValueError, match="manifest client_id does not match"):
        load_engagement(key, storage_root=storage_root)


def test_manual_vat_transaction_ids_preserved(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    vat_ids = ["TX000001", "TX000099"]

    key = save_engagement(
        make_client_setup(),
        make_transactions(app_module),
        manual_vat_transaction_ids=vat_ids,
        storage_root=storage_root,
    )
    loaded = load_engagement(key, storage_root=storage_root)

    assert loaded["manual_vat_transaction_ids"] == vat_ids


def test_loaded_period_dates_are_iso_strings(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    key = save_engagement(
        make_client_setup(),
        make_transactions(app_module),
        storage_root=storage_root,
    )
    loaded = load_engagement(key, storage_root=storage_root)

    assert loaded["client_setup"]["period_start"] == "2025-01-01"
    assert loaded["client_setup"]["period_end"] == "2025-12-31"


def test_delete_engagement_for_tests(app_module, tmp_path):
    storage_root = tmp_path / "engagements"
    key = save_engagement(
        make_client_setup(),
        make_transactions(app_module),
        storage_root=storage_root,
    )

    delete_engagement(key, storage_root=storage_root)

    assert not (storage_root / key).exists()

"""File-backed persistence for Lucky Cookie engagements."""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from modules.entity_finance_models import as_jsonable
from modules.entity_finance_validation import (
    normalize_currency,
    validate_entity_finance_config,
    validate_reporting_period,
)
from modules.workflow_config import WorkflowType, workflow_type_from_setup

SCHEMA_VERSION = 1

CLIENT_ID_PATTERN = re.compile(r"^[a-z0-9_-]+$")
ENGAGEMENT_KEY_PATTERN = re.compile(r"^[a-z0-9_-]+_\d{8}_\d{8}$")

DEFAULT_STORAGE_ROOT = Path("database/engagements")

MANIFEST_FILENAME = "manifest.json"
CLIENT_SETUP_FILENAME = "client_setup.json"
TRANSACTIONS_FILENAME = "transactions.csv"
MANUAL_VAT_IDS_FILENAME = "manual_vat_transaction_ids.json"

PERSISTED_FILENAMES = (
    MANIFEST_FILENAME,
    CLIENT_SETUP_FILENAME,
    TRANSACTIONS_FILENAME,
    MANUAL_VAT_IDS_FILENAME,
)

STANDARD_COLUMNS = [
    "Transaction ID",
    "Date",
    "Vendor / Customer",
    "Description",
    "Invoice Number",
    "Reference",
    "Money In",
    "Money Out",
    "Amount",
    "Bank Balance",
    "Currency",
    "Exchange Rate",
    "Transaction Type",
    "Account",
    "VAT Jurisdiction",
    "VAT Rate",
    "VAT Amount",
    "Net Amount",
    "Debit Account",
    "Credit Account",
    "Review Status",
    "Rule Applied",
    "Notes",
]

NUMERIC_COLUMNS = [
    "Money In",
    "Money Out",
    "Amount",
    "Bank Balance",
    "Exchange Rate",
    "VAT Amount",
    "Net Amount",
]

STRING_COLUMNS = [
    column
    for column in STANDARD_COLUMNS
    if column not in NUMERIC_COLUMNS and column != "Date"
]

REQUIRED_CLIENT_SETUP_FIELDS = ("client_id", "period_start", "period_end")


def build_engagement_key(
    client_id: str,
    period_start: date | datetime | str,
    period_end: date | datetime | str,
) -> str:
    """Build a filesystem-safe engagement key from client ID and period dates."""
    _validate_client_id(client_id)
    start = _coerce_date(period_start, "period_start")
    end = _coerce_date(period_end, "period_end")
    return f"{client_id}_{start.strftime('%Y%m%d')}_{end.strftime('%Y%m%d')}"


def validate_engagement_key(engagement_key: str) -> None:
    """Reject engagement keys that are blank or unsafe for filesystem use."""
    if not engagement_key or not isinstance(engagement_key, str):
        raise ValueError("Engagement key is required.")

    if ".." in engagement_key or "/" in engagement_key or "\\" in engagement_key:
        raise ValueError(f"Unsafe engagement key: {engagement_key!r}")

    if not ENGAGEMENT_KEY_PATTERN.fullmatch(engagement_key.strip()):
        raise ValueError(f"Invalid engagement key format: {engagement_key!r}")


def resolve_engagement_dir(engagement_key: str, storage_root: Path | str | None = None) -> Path:
    """Return the resolved engagement directory and verify it stays under storage_root."""
    validate_engagement_key(engagement_key)

    root = Path(storage_root or DEFAULT_STORAGE_ROOT).resolve()
    engagement_dir = (root / engagement_key).resolve()

    if engagement_dir == root or root not in engagement_dir.parents:
        raise ValueError(f"Unsafe engagement path for key: {engagement_key!r}")

    return engagement_dir


def save_engagement(
    client_setup: dict[str, Any],
    transactions: pd.DataFrame,
    manual_vat_transaction_ids: list[str] | None = None,
    storage_root: Path | str | None = None,
) -> str:
    """
    Persist an engagement snapshot atomically.

    Returns the engagement key used for storage.
    """
    _validate_client_setup(client_setup)
    prepared_transactions = _prepare_transactions_for_save(transactions)

    client_id = client_setup["client_id"]
    period_start = _coerce_date(client_setup["period_start"], "period_start")
    period_end = _coerce_date(client_setup["period_end"], "period_end")
    engagement_key = build_engagement_key(client_id, period_start, period_end)

    engagement_dir = resolve_engagement_dir(engagement_key, storage_root)
    serializable_setup = _serialize_client_setup(client_setup)
    manifest = _build_manifest(
        engagement_key=engagement_key,
        client_id=client_id,
        period_start=period_start,
        period_end=period_end,
        transaction_count=len(prepared_transactions),
        client_setup=serializable_setup,
    )
    vat_ids = list(manual_vat_transaction_ids or [])

    tmp_dir = engagement_dir / ".save_tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True)

    try:
        _write_json(tmp_dir / MANIFEST_FILENAME, manifest)
        _write_json(tmp_dir / CLIENT_SETUP_FILENAME, serializable_setup)
        _write_json(tmp_dir / MANUAL_VAT_IDS_FILENAME, vat_ids)
        prepared_transactions.to_csv(tmp_dir / TRANSACTIONS_FILENAME, index=False)

        _validate_saved_snapshot(tmp_dir, engagement_key)

        engagement_dir.mkdir(parents=True, exist_ok=True)
        for filename in PERSISTED_FILENAMES:
            os.replace(tmp_dir / filename, engagement_dir / filename)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return engagement_key


def load_engagement(
    engagement_key: str,
    storage_root: Path | str | None = None,
) -> dict[str, Any]:
    """Load a saved engagement snapshot from disk."""
    engagement_dir = resolve_engagement_dir(engagement_key, storage_root)
    manifest_path = engagement_dir / MANIFEST_FILENAME

    if not manifest_path.exists():
        raise FileNotFoundError(
            f"Engagement {engagement_key!r} not found: missing {MANIFEST_FILENAME}."
        )

    return _load_snapshot_from_dir(engagement_dir, expected_key=engagement_key)


def list_engagements(storage_root: Path | str | None = None) -> list[dict[str, Any]]:
    """
    List saved engagements with lightweight manifest metadata.

    Folders without manifest.json are ignored. Folders with invalid manifests
    are skipped rather than failing the whole listing.
    """
    root = Path(storage_root or DEFAULT_STORAGE_ROOT)
    if not root.exists():
        return []

    records: list[dict[str, Any]] = []

    for entry in root.iterdir():
        if not entry.is_dir():
            continue

        manifest_path = entry / MANIFEST_FILENAME
        if not manifest_path.exists():
            continue

        try:
            manifest = _read_json(manifest_path)
            _validate_manifest(manifest, expected_key=entry.name)
            records.append(_manifest_list_record(manifest))
        except (ValueError, json.JSONDecodeError, OSError):
            continue

    records.sort(key=lambda record: record["saved_at"], reverse=True)
    return records


def delete_engagement(
    engagement_key: str,
    storage_root: Path | str | None = None,
) -> None:
    """Remove a saved engagement directory. Intended for tests only."""
    engagement_dir = resolve_engagement_dir(engagement_key, storage_root)
    if engagement_dir.exists():
        shutil.rmtree(engagement_dir)


def _validate_client_id(client_id: str) -> None:
    if client_id == "":
        raise ValueError("Client ID is required.")

    if not CLIENT_ID_PATTERN.fullmatch(client_id):
        raise ValueError(
            "Client ID may only contain lowercase letters (a-z), numbers (0-9), "
            "underscores (_), and hyphens (-)."
        )


def _coerce_date(value: Any, field_name: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as error:
            raise ValueError(f"Invalid {field_name}: {value!r}") from error

    raise ValueError(f"Invalid {field_name}: {value!r}")


def _validate_client_setup(client_setup: dict[str, Any]) -> None:
    if not isinstance(client_setup, dict):
        raise ValueError("client_setup must be a dictionary.")

    for field in REQUIRED_CLIENT_SETUP_FIELDS:
        if field not in client_setup:
            raise ValueError(f"client_setup is missing required field: {field}")

    _validate_client_id(str(client_setup["client_id"]))
    period_start = _coerce_date(client_setup["period_start"], "period_start")
    period_end = _coerce_date(client_setup["period_end"], "period_end")
    if workflow_type_from_setup(client_setup) is WorkflowType.ENTITY_FINANCE:
        start_value = (
            client_setup["period_start"]
            if isinstance(client_setup["period_start"], str)
            else period_start.isoformat()
        )
        end_value = (
            client_setup["period_end"]
            if isinstance(client_setup["period_end"], str)
            else period_end.isoformat()
        )
        validate_reporting_period(start_value, end_value)
        entity_config = client_setup.get("entity_finance_config", {})
        validate_entity_finance_config(entity_config)
        setup_currency = normalize_currency(
            client_setup.get("currency"), "Client Setup Currency"
        )
        if setup_currency != entity_config["currencies"]["base_currency"]:
            raise ValueError("Client Setup Currency must match Entity Finance Base Currency.")
        client_setup["currency"] = setup_currency


def _prepare_transactions_for_save(transactions: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(transactions, pd.DataFrame):
        raise ValueError("transactions must be a pandas DataFrame.")

    if list(transactions.columns) != STANDARD_COLUMNS:
        raise ValueError(
            "transactions columns must exactly match STANDARD_COLUMNS in order."
        )

    prepared = transactions.copy()
    prepared["Transaction ID"] = prepared["Transaction ID"].astype(str)
    return prepared[STANDARD_COLUMNS]


def _serialize_client_setup(client_setup: dict[str, Any]) -> dict[str, Any]:
    serialized = as_jsonable(client_setup)
    serialized["period_start"] = _coerce_date(
        client_setup["period_start"], "period_start"
    ).isoformat()
    serialized["period_end"] = _coerce_date(
        client_setup["period_end"], "period_end"
    ).isoformat()
    return serialized


def _build_manifest(
    *,
    engagement_key: str,
    client_id: str,
    period_start: date,
    period_end: date,
    transaction_count: int,
    client_setup: dict[str, Any],
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "engagement_key": engagement_key,
        "client_id": client_id,
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "saved_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "transaction_count": transaction_count,
    }

    if client_setup.get("client_company_name"):
        manifest["client_company_name"] = client_setup["client_company_name"]
    if client_setup.get("currency"):
        manifest["currency"] = client_setup["currency"]

    return manifest


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _validate_manifest(manifest: dict[str, Any], *, expected_key: str | None = None) -> None:
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object.")

    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported engagement schema version: {manifest.get('schema_version')!r}"
        )

    required_fields = (
        "engagement_key",
        "client_id",
        "period_start",
        "period_end",
        "saved_at",
        "transaction_count",
    )
    for field in required_fields:
        if field not in manifest:
            raise ValueError(f"manifest is missing required field: {field}")

    if expected_key is not None and manifest["engagement_key"] != expected_key:
        raise ValueError(
            "manifest engagement_key does not match the requested engagement key."
        )


def _validate_manifest_matches_client_setup(
    manifest: dict[str, Any],
    client_setup: dict[str, Any],
) -> None:
    if manifest["client_id"] != client_setup.get("client_id"):
        raise ValueError("manifest client_id does not match client_setup client_id.")

    if manifest["period_start"] != client_setup.get("period_start"):
        raise ValueError("manifest period_start does not match client_setup period_start.")

    if manifest["period_end"] != client_setup.get("period_end"):
        raise ValueError("manifest period_end does not match client_setup period_end.")


def _load_transactions_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Missing {TRANSACTIONS_FILENAME}.")

    frame = pd.read_csv(path, dtype={"Transaction ID": str}, keep_default_na=False)

    if list(frame.columns) != STANDARD_COLUMNS:
        raise ValueError(
            "Loaded transactions columns must exactly match STANDARD_COLUMNS in order."
        )

    frame["Transaction ID"] = frame["Transaction ID"].astype(str)
    frame["Date"] = pd.to_datetime(frame["Date"], errors="raise")

    for column in STRING_COLUMNS:
        frame[column] = frame[column].fillna("").astype(str)

    for column in NUMERIC_COLUMNS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    return frame[STANDARD_COLUMNS]


def _validate_saved_snapshot(snapshot_dir: Path, expected_key: str) -> None:
    _load_snapshot_from_dir(snapshot_dir, expected_key=expected_key)


def _load_snapshot_from_dir(snapshot_dir: Path, *, expected_key: str) -> dict[str, Any]:
    manifest = _read_json(snapshot_dir / MANIFEST_FILENAME)
    client_setup = _read_json(snapshot_dir / CLIENT_SETUP_FILENAME)
    manual_vat_transaction_ids = _read_json(snapshot_dir / MANUAL_VAT_IDS_FILENAME)
    transactions = _load_transactions_csv(snapshot_dir / TRANSACTIONS_FILENAME)

    _validate_manifest(manifest, expected_key=expected_key)
    _validate_client_setup(client_setup)
    _validate_manifest_matches_client_setup(manifest, client_setup)

    if not isinstance(manual_vat_transaction_ids, list):
        raise ValueError("manual_vat_transaction_ids must be a JSON list.")

    if manifest["transaction_count"] != len(transactions):
        raise ValueError(
            "manifest transaction_count does not match loaded transactions row count."
        )

    return {
        "manifest": manifest,
        "client_setup": client_setup,
        "transactions": transactions,
        "manual_vat_transaction_ids": manual_vat_transaction_ids,
    }


def _manifest_list_record(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        "engagement_key": manifest["engagement_key"],
        "client_id": manifest["client_id"],
        "period_start": manifest["period_start"],
        "period_end": manifest["period_end"],
        "saved_at": manifest["saved_at"],
        "transaction_count": manifest["transaction_count"],
        "client_company_name": manifest.get("client_company_name", ""),
        "currency": manifest.get("currency", ""),
    }

"""Mapping module — Global and Client Mapping Library loading and validation.

The Mapping Library maps raw transaction descriptions to WTB Codes.
The file-backed WTB Master (modules/trial_balance.py) remains the single
source of truth for account codes, names, groups, and classifications —
this module stores WTB Codes only and never duplicates account metadata.
"""

import re
from pathlib import Path

import pandas as pd

from modules.trial_balance import load_wtb_master

DEFAULT_MAPPING_LIBRARY_PATH = Path("templates/default_mapping_library.xlsx")

GLOBAL_MAPPING_SHEET = "Global Mapping"
CLIENT_MAPPING_SHEET = "Client Mapping"

GLOBAL_MAPPING_COLUMNS = ["Raw Description", "WTB Code", "Active", "Notes"]
CLIENT_MAPPING_COLUMNS = ["Client ID", "Raw Description", "WTB Code", "Active", "Notes"]

VALID_ACTIVE_VALUES = {"Yes", "No"}

# Same Client ID contract as Client Setup (M1):
# lowercase letters, numbers, underscore, and hyphen only.
CLIENT_ID_PATTERN = re.compile(r"^[a-z0-9_-]+$")

# "Rule Applied" labels recorded when the mapping engine fills a blank Account
RULE_APPLIED_CLIENT_MAPPING = "Client Mapping"
RULE_APPLIED_GLOBAL_MAPPING = "Global Mapping"


def normalize_description(value) -> str:
    """
    Normalise a raw description for exact Mapping Library lookup.

    Contract: convert to string, trim leading/trailing whitespace,
    collapse repeated whitespace into one space, convert to uppercase.
    Punctuation is preserved.
    """
    return re.sub(r"\s+", " ", str(value).strip()).upper()


def _excel_row(index: int) -> int:
    """Convert a 0-based data row index to its 1-based Excel row number."""
    return index + 2  # +1 for the header row, +1 for 1-based numbering


def _read_mapping_sheet(
    path: Path | str,
    sheet_name: str,
    required_columns: list[str],
) -> pd.DataFrame:
    """Read one mapping worksheet, validate structure, and clean values."""
    mapping_path = Path(path)

    if not mapping_path.exists():
        raise ValueError(f"Mapping Library file not found: {mapping_path}")

    try:
        sheet = pd.read_excel(mapping_path, sheet_name=sheet_name, dtype=str)
    except ValueError as error:
        raise ValueError(
            f"Could not read worksheet '{sheet_name}' from {mapping_path}: {error}"
        ) from error

    missing_columns = [column for column in required_columns if column not in sheet.columns]
    if missing_columns:
        raise ValueError(
            f"{sheet_name} is missing required columns: " + ", ".join(missing_columns)
        )

    sheet = sheet[required_columns].copy()

    # Normalise cell values (all values stay strings; blanks become empty strings)
    for column in required_columns:
        sheet[column] = sheet[column].apply(
            lambda value: "" if pd.isna(value) else str(value).strip()
        )

    # Drop fully blank rows; an empty worksheet is a valid zero-mapping state
    sheet = sheet[(sheet != "").any(axis=1)].reset_index(drop=True)

    return sheet


def _validate_client_ids(sheet: pd.DataFrame, sheet_name: str) -> None:
    """Reject blank or invalid Client ID values."""
    blank_rows = [_excel_row(index) for index in sheet.index[sheet["Client ID"] == ""]]
    if blank_rows:
        raise ValueError(
            f"{sheet_name} has rows with a blank Client ID "
            f"(Excel rows: {', '.join(map(str, blank_rows))})."
        )

    invalid = sheet[~sheet["Client ID"].apply(lambda value: bool(CLIENT_ID_PATTERN.fullmatch(value)))]
    if not invalid.empty:
        details = ", ".join(
            f"'{row['Client ID']}' (Excel row {_excel_row(index)})"
            for index, row in invalid.iterrows()
        )
        raise ValueError(
            f"{sheet_name} has invalid Client ID values (expected lowercase letters, "
            f"numbers, underscores, and hyphens only): {details}"
        )


def _validate_mapping_rows(
    sheet: pd.DataFrame,
    sheet_name: str,
    wtb_master: pd.DataFrame,
    with_client_id: bool,
) -> None:
    """Apply the shared mapping validation rules to a cleaned worksheet."""
    blank_description_rows = [
        _excel_row(index) for index in sheet.index[sheet["Raw Description"] == ""]
    ]
    if blank_description_rows:
        raise ValueError(
            f"{sheet_name} has rows with a blank Raw Description "
            f"(Excel rows: {', '.join(map(str, blank_description_rows))})."
        )

    blank_code_rows = [_excel_row(index) for index in sheet.index[sheet["WTB Code"] == ""]]
    if blank_code_rows:
        raise ValueError(
            f"{sheet_name} has rows with a blank WTB Code "
            f"(Excel rows: {', '.join(map(str, blank_code_rows))})."
        )

    invalid_active = sheet[~sheet["Active"].isin(VALID_ACTIVE_VALUES)]
    if not invalid_active.empty:
        details = ", ".join(
            f"'{row['Active'] or '(blank)'}' (Excel row {_excel_row(index)})"
            for index, row in invalid_active.iterrows()
        )
        raise ValueError(
            f"{sheet_name} has invalid Active values (expected 'Yes' or 'No'): {details}"
        )

    # Duplicate and conflicting mappings, keyed on the normalised description
    # (plus Client ID for client mappings)
    normalized = sheet["Raw Description"].apply(normalize_description)
    if with_client_id:
        keys = list(zip(sheet["Client ID"], normalized))
        describe_key = lambda key: f"Client ID '{key[0]}' + '{key[1]}'"
    else:
        keys = list(normalized)
        describe_key = lambda key: f"'{key}'"

    key_series = pd.Series(keys, index=sheet.index)
    duplicates = []
    conflicts = []

    for key, group_index in key_series.groupby(key_series).groups.items():
        if len(group_index) < 2:
            continue
        codes = set(sheet.loc[group_index, "WTB Code"])
        rows = ", ".join(str(_excel_row(index)) for index in group_index)
        if len(codes) > 1:
            conflicts.append(
                f"{describe_key(key)} maps to multiple WTB Codes "
                f"({', '.join(sorted(codes))}) (Excel rows: {rows})"
            )
        else:
            duplicates.append(f"{describe_key(key)} (Excel rows: {rows})")

    if conflicts:
        raise ValueError(
            f"{sheet_name} has conflicting mappings for the same normalized "
            f"Raw Description: " + "; ".join(conflicts)
        )

    if duplicates:
        raise ValueError(
            f"{sheet_name} has duplicate mappings for the same normalized "
            f"Raw Description: " + "; ".join(duplicates)
        )

    # WTB Codes must exist in the WTB Master and reference active accounts
    wtb_active_by_code = dict(zip(wtb_master["Code"], wtb_master["Active"]))

    unknown_codes = sorted(
        {code for code in sheet["WTB Code"] if code not in wtb_active_by_code}
    )
    if unknown_codes:
        raise ValueError(
            f"{sheet_name} references WTB Codes that do not exist in the "
            f"WTB Master: " + ", ".join(unknown_codes)
        )

    inactive_codes = sorted(
        {code for code in sheet["WTB Code"] if wtb_active_by_code[code] != "Yes"}
    )
    if inactive_codes:
        raise ValueError(
            f"{sheet_name} references WTB Codes for inactive WTB accounts: "
            + ", ".join(inactive_codes)
        )


def load_global_mapping(
    path: Path | str = DEFAULT_MAPPING_LIBRARY_PATH,
    wtb_master: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    Load and validate the Global Mapping worksheet.

    Accepts an already-loaded WTB Master DataFrame; loads it from the
    default template when not provided.

    Raises ValueError with a clear message when validation fails.
    """
    if wtb_master is None:
        wtb_master = load_wtb_master()

    sheet = _read_mapping_sheet(path, GLOBAL_MAPPING_SHEET, GLOBAL_MAPPING_COLUMNS)
    _validate_mapping_rows(sheet, GLOBAL_MAPPING_SHEET, wtb_master, with_client_id=False)
    return sheet


def load_client_mapping(
    path: Path | str = DEFAULT_MAPPING_LIBRARY_PATH,
    wtb_master: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    Load and validate the Client Mapping worksheet.

    Accepts an already-loaded WTB Master DataFrame; loads it from the
    default template when not provided.

    Raises ValueError with a clear message when validation fails.
    """
    if wtb_master is None:
        wtb_master = load_wtb_master()

    sheet = _read_mapping_sheet(path, CLIENT_MAPPING_SHEET, CLIENT_MAPPING_COLUMNS)
    _validate_client_ids(sheet, CLIENT_MAPPING_SHEET)
    _validate_mapping_rows(sheet, CLIENT_MAPPING_SHEET, wtb_master, with_client_id=True)
    return sheet


def load_mapping_library(
    path: Path | str = DEFAULT_MAPPING_LIBRARY_PATH,
    wtb_master: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Load and validate the full Mapping Library workbook.

    Returns (global_mapping, client_mapping) as clean DataFrames.
    """
    if wtb_master is None:
        wtb_master = load_wtb_master()

    global_mapping = load_global_mapping(path, wtb_master)
    client_mapping = load_client_mapping(path, wtb_master)
    return global_mapping, client_mapping


# ---------------------------------------------------------------------------
# Exact Mapping Engine
# ---------------------------------------------------------------------------


def _is_blank(value) -> bool:
    """Return True when a cell is empty, None, NaN, or whitespace-only."""
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return str(value).strip() == ""


def _active_lookup(mapping: pd.DataFrame) -> dict[str, str]:
    """Build a normalized-description → WTB Code lookup from active rows."""
    active_rows = mapping[mapping["Active"] == "Yes"]
    return {
        normalize_description(row["Raw Description"]): row["WTB Code"]
        for _, row in active_rows.iterrows()
    }


def apply_exact_mappings(
    transactions: pd.DataFrame,
    client_id: str,
    global_mapping: pd.DataFrame,
    client_mapping: pd.DataFrame,
    wtb_master: pd.DataFrame,
) -> pd.DataFrame:
    """
    Fill blank Account values using exact Mapping Library matches.

    Lookup order per transaction:
    1. Active Client Mapping match on (client_id, normalized Description)
    2. Active Global Mapping match on normalized Description
    3. No mapping found — Account stays blank (no Suspense fallback)

    Matched WTB Codes are resolved to Account Names via the WTB Master.
    When a blank Account is filled, "Rule Applied" (if present) records the
    source: "Client Mapping" or "Global Mapping". Existing Account values
    are never overwritten (and their Rule Applied values stay unchanged),
    rows/columns/order are preserved, and the input DataFrame is not modified.

    Raises ValueError for an invalid client_id, or when a matched WTB Code
    cannot be resolved to an active WTB account.
    """
    if not CLIENT_ID_PATTERN.fullmatch(str(client_id)):
        raise ValueError(
            f"Invalid client_id '{client_id}': expected lowercase letters (a-z), "
            "numbers (0-9), underscores (_), and hyphens (-) only."
        )

    account_name_by_code = dict(zip(wtb_master["Code"], wtb_master["Account Name"]))
    wtb_active_by_code = dict(zip(wtb_master["Code"], wtb_master["Active"]))

    client_rows = client_mapping[client_mapping["Client ID"] == str(client_id)]
    client_lookup = _active_lookup(client_rows)
    global_lookup = _active_lookup(global_mapping)

    def resolve_account_name(wtb_code: str, description) -> str:
        if wtb_code not in account_name_by_code:
            raise ValueError(
                f"Mapping for description '{description}' points to WTB Code "
                f"'{wtb_code}', which does not exist in the WTB Master."
            )
        if wtb_active_by_code[wtb_code] != "Yes":
            raise ValueError(
                f"Mapping for description '{description}' points to WTB Code "
                f"'{wtb_code}', which references an inactive WTB account."
            )
        return account_name_by_code[wtb_code]

    mapped = transactions.copy()

    # An all-blank Account column can arrive as float64 (NaN); make it able
    # to hold Account Name strings without changing any values
    if "Account" in mapped.columns and mapped["Account"].dtype != object:
        mapped["Account"] = mapped["Account"].astype(object)

    for index, row in mapped.iterrows():
        if not _is_blank(row.get("Account", "")):
            continue

        description = row.get("Description", "")
        if _is_blank(description):
            continue
        normalized = normalize_description(description)

        rule_applied = RULE_APPLIED_CLIENT_MAPPING
        wtb_code = client_lookup.get(normalized)
        if wtb_code is None:
            rule_applied = RULE_APPLIED_GLOBAL_MAPPING
            wtb_code = global_lookup.get(normalized)
        if wtb_code is None:
            continue

        mapped.at[index, "Account"] = resolve_account_name(wtb_code, description)
        if "Rule Applied" in mapped.columns:
            mapped.at[index, "Rule Applied"] = rule_applied

    return mapped

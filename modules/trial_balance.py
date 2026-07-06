"""Trial balance module — Working Trial Balance Master loading and validation."""

from pathlib import Path

import pandas as pd

DEFAULT_WTB_PATH = Path("templates/default_wtb.xlsx")
WTB_SHEET_NAME = "WTB Master"

WTB_REQUIRED_COLUMNS = [
    "Code",
    "Account Name",
    "Account Group",
    "P&L / Balance Sheet",
    "Active",
]

TB_CLASSIFICATION_PL = "Profit & Loss"
TB_CLASSIFICATION_BS = "Balance Sheet"

VALID_CLASSIFICATIONS = {TB_CLASSIFICATION_PL, TB_CLASSIFICATION_BS}
VALID_ACTIVE_VALUES = {"Yes", "No"}


def load_wtb_master(path: Path | str = DEFAULT_WTB_PATH) -> pd.DataFrame:
    """
    Load and validate the Working Trial Balance Master workbook.

    Reads the "WTB Master" worksheet, validates its structure and content,
    and returns a clean DataFrame with Code preserved as a string.

    Raises ValueError with a clear message when validation fails.
    """
    wtb_path = Path(path)

    if not wtb_path.exists():
        raise ValueError(f"WTB Master file not found: {wtb_path}")

    try:
        wtb = pd.read_excel(wtb_path, sheet_name=WTB_SHEET_NAME, dtype={"Code": str})
    except ValueError as error:
        raise ValueError(
            f"Could not read worksheet '{WTB_SHEET_NAME}' from {wtb_path}: {error}"
        ) from error

    missing_columns = [column for column in WTB_REQUIRED_COLUMNS if column not in wtb.columns]
    if missing_columns:
        raise ValueError(
            "WTB Master is missing required columns: " + ", ".join(missing_columns)
        )

    wtb = wtb[WTB_REQUIRED_COLUMNS].copy()

    # Normalise text values (Code stays a string; blanks become empty strings)
    for column in WTB_REQUIRED_COLUMNS:
        wtb[column] = wtb[column].apply(
            lambda value: "" if pd.isna(value) else str(value).strip()
        )

    # Drop fully blank rows before validation
    wtb = wtb[(wtb != "").any(axis=1)].reset_index(drop=True)

    if wtb.empty:
        raise ValueError("WTB Master contains no accounts.")

    blank_code_rows = wtb[wtb["Code"] == ""]
    if not blank_code_rows.empty:
        names = ", ".join(blank_code_rows["Account Name"].replace("", "(blank)"))
        raise ValueError(f"WTB Master has rows with a blank Code: {names}")

    blank_name_rows = wtb[wtb["Account Name"] == ""]
    if not blank_name_rows.empty:
        codes = ", ".join(blank_name_rows["Code"])
        raise ValueError(f"WTB Master has rows with a blank Account Name: {codes}")

    duplicate_codes = sorted(wtb.loc[wtb["Code"].duplicated(), "Code"].unique())
    if duplicate_codes:
        raise ValueError("WTB Master has duplicate Codes: " + ", ".join(duplicate_codes))

    duplicate_names = sorted(
        wtb.loc[wtb["Account Name"].duplicated(), "Account Name"].unique()
    )
    if duplicate_names:
        raise ValueError(
            "WTB Master has duplicate Account Names: " + ", ".join(duplicate_names)
        )

    invalid_classifications = wtb[~wtb["P&L / Balance Sheet"].isin(VALID_CLASSIFICATIONS)]
    if not invalid_classifications.empty:
        details = ", ".join(
            f"{row['Account Name']} ({row['P&L / Balance Sheet'] or '(blank)'})"
            for _, row in invalid_classifications.iterrows()
        )
        raise ValueError(
            "WTB Master has invalid P&L / Balance Sheet values "
            f"(expected '{TB_CLASSIFICATION_PL}' or '{TB_CLASSIFICATION_BS}'): {details}"
        )

    invalid_active = wtb[~wtb["Active"].isin(VALID_ACTIVE_VALUES)]
    if not invalid_active.empty:
        details = ", ".join(
            f"{row['Account Name']} ({row['Active'] or '(blank)'})"
            for _, row in invalid_active.iterrows()
        )
        raise ValueError(
            "WTB Master has invalid Active values (expected 'Yes' or 'No'): " + details
        )

    return wtb

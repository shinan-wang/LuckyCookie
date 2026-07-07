"""Small shared helpers for the regression suite."""

import pandas as pd
from openpyxl import load_workbook

from modules.mapping import CLIENT_MAPPING_COLUMNS, GLOBAL_MAPPING_COLUMNS

WTB_TEMPLATE = "templates/default_wtb.xlsx"
MAPPING_TEMPLATE = "templates/default_mapping_library.xlsx"

CLIENT_SETUP = {
    "client_id": "acme_ltd",
    "client_company_name": "Acme Ltd",
    "client_type": "Consultant / Freelancer",
    "jurisdiction": "Ireland",
    "currency": "EUR (€)",
    "vat_registered": "Yes",
    "recommended_vat_rate": "23%",
    "default_vat_rate": "23%",
    "period_start": "2026-01-01",
    "period_end": "2026-12-31",
}

TRIAL_BALANCE_COLUMNS = [
    "Code",
    "Account Name",
    "P&L / Balance Sheet",
    "Current Year Debit",
    "Current Year Credit",
    "Prior Year Debit",
    "Prior Year Credit",
]


def make_global_mapping(rows: list[list]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=GLOBAL_MAPPING_COLUMNS)


def make_client_mapping(rows: list[list]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=CLIENT_MAPPING_COLUMNS)


def workbook_variant(source_path: str, mutate, tmp_path) -> str:
    """Copy a shipped template, apply a mutation, save under tmp_path."""
    workbook = load_workbook(source_path)
    mutate(workbook)
    target = tmp_path / "variant.xlsx"
    workbook.save(target)
    return str(target)


def standardise(app, raw_data: pd.DataFrame, amount_column: str = "Amt") -> pd.DataFrame:
    """Run a raw upload through build_standardised_dataframe with defaults."""
    return app.build_standardised_dataframe(
        raw_data=raw_data,
        date_column="Date",
        description_column="Details",
        reference_column=app.NONE_COLUMN,
        vendor_column=app.NONE_COLUMN,
        invoice_column=app.NONE_COLUMN,
        balance_column=app.NONE_COLUMN,
        amount_mode=app.AMOUNT_MODE_SINGLE,
        amount_column=amount_column,
        money_in_column=app.NONE_COLUMN,
        money_out_column=app.NONE_COLUMN,
        client_setup=CLIENT_SETUP,
    )


def make_transactions(app, descriptions_amounts: list[tuple[str, float, str]]) -> pd.DataFrame:
    """
    Build minimal standard-schema transactions from
    (description, amount, account) tuples.
    """
    count = len(descriptions_amounts)
    frame = pd.DataFrame({column: [""] * count for column in app.STANDARD_COLUMNS})
    frame["Transaction ID"] = [f"TX{i:06d}" for i in range(1, count + 1)]
    frame["Date"] = "2026-01-05"
    frame["Description"] = [d for d, _, _ in descriptions_amounts]
    frame["Amount"] = [a for _, a, _ in descriptions_amounts]
    frame["Account"] = [acc for _, _, acc in descriptions_amounts]
    frame["Review Status"] = "Reviewed"
    frame["Rule Applied"] = "No"
    return frame

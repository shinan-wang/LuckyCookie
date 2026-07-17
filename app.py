"""Lucky Cookie — personal AI bookkeeping application (v0.1 Bookkeeper MVP)."""

import os
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast

import pandas as pd
import streamlit as st

from modules.ai_review import (
    AI_CONFIRMED_RULE,
    ClassificationProposal,
    apply_confirmed_classification,
    proposal_matches_snapshot,
    select_unresolved_transactions,
)
from modules.engagement import (
    MANIFEST_FILENAME,
    build_engagement_key,
    list_engagements,
    load_engagement,
    resolve_engagement_dir,
    save_engagement,
)
from modules.mapping import (
    MappingConflictError,
    RULE_APPLIED_CLIENT_MAPPING,
    RULE_APPLIED_GLOBAL_MAPPING,
    apply_exact_mappings,
    ensure_runtime_mapping_library,
    load_mapping_library,
    remember_client_mapping,
)
from modules.openai_service import (
    DEFAULT_OPENAI_MODEL,
    OpenAIClassificationError,
    run_unresolved_classification,
)
from modules.ai_telemetry import (
    FallbackReason,
    TelemetryRun,
    configured_model_name,
    finish_ai_run,
    start_ai_run,
)
from modules.trial_balance import load_wtb_master

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

EXPORT_DIR = Path("exports/excel")
AI_CLASSIFICATION_BATCH_SIZE = 25
NONE_COLUMN = "(None)"
NO_VAT = "No VAT"

JURISDICTIONS = ["Ireland", "United Kingdom", "Hong Kong", "Mainland China"]

CLIENT_TYPES = [
    "General Service Business",
    "Consultant / Freelancer",
    "E-commerce / Shopify",
    "Retail / Shop",
    "Restaurant / Café",
    "Hotel / Accommodation",
    "Construction",
    "Property Rental",
    "S-Corp / Owner-managed Business",
    "Holding / Investment Company",
    "Nonprofit",
    "Other",
]

# Guidance only — does not change VAT or currency settings automatically
CLIENT_TYPE_GUIDANCE = {
    "General Service Business": (
        "Common bookkeeping focus: sales income, operating expenses, "
        "VAT/GST review, bank reconciliation."
    ),
    "Consultant / Freelancer": (
        "Common bookkeeping focus: service income, software subscriptions, "
        "travel, home office and professional fees."
    ),
    "E-commerce / Shopify": (
        "Common bookkeeping focus: Shopify payouts, Stripe/PayPal fees, "
        "VAT/OSS, inventory and sales channel reconciliation."
    ),
    "Retail / Shop": (
        "Common bookkeeping focus: till sales, card receipts, stock purchases, "
        "rent and operating expenses."
    ),
    "Restaurant / Café": (
        "Common bookkeeping focus: daily sales, food and beverage costs, "
        "staff costs, tips and reduced VAT categories where applicable."
    ),
    "Hotel / Accommodation": (
        "Common bookkeeping focus: room revenue, booking platform fees, "
        "housekeeping costs and seasonal cash flow."
    ),
    "Construction": (
        "Common bookkeeping focus: contract income, subcontractor payments, "
        "materials, plant hire and work-in-progress review."
    ),
    "Property Rental": (
        "Common bookkeeping focus: rental income, mortgage interest, repairs, "
        "management fees and owner withdrawals."
    ),
    "S-Corp / Owner-managed Business": (
        "Common bookkeeping focus: payroll, owner distributions, retirement "
        "contributions, reimbursements and tax-ready records."
    ),
    "Holding / Investment Company": (
        "Common bookkeeping focus: investment income, management fees, "
        "intercompany balances and director/shareholder loans."
    ),
    "Nonprofit": (
        "Common bookkeeping focus: donations, grants, restricted funds, "
        "expenses by programme and year-end CPA support."
    ),
    "Other": (
        "Use professional judgement and review the client's accounting records carefully."
    ),
}

# Extra reminders for client types that often need special VAT review
CLIENT_TYPE_ALERTS = {
    "E-commerce / Shopify": (
        "For e-commerce clients, review marketplace, Shopify, Stripe/PayPal, "
        "and VAT/OSS treatment separately."
    ),
    "Property Rental": (
        "Property rental VAT/tax treatment depends on property type and "
        "jurisdiction. Review before posting."
    ),
    "Nonprofit": (
        "Nonprofit accounting may involve grants, restricted funds, and "
        "special reporting requirements."
    ),
}

# Default currency for each jurisdiction (user can override)
JURISDICTION_CURRENCIES = {
    "Ireland": "EUR (€)",
    "United Kingdom": "GBP (£)",
    "Hong Kong": "HKD (HK$)",
    "Mainland China": "CNY (¥)",
}

CURRENCY_OPTIONS = list(JURISDICTION_CURRENCIES.values())

# Excel values stay numeric and symbol-free; headers identify the selected currency.
EXCEL_CURRENCY_FORMATS = {
    "EUR (€)": "#,##0.00",
    "GBP (£)": "#,##0.00",
    "HKD (HK$)": "#,##0.00",
    "CNY (¥)": "#,##0.00",
}

MONETARY_COLUMN_NAMES = frozenset(
    {
        "Money In",
        "Money Out",
        "Amount",
        "Bank Balance",
        "Debit",
        "Credit",
        "Running Balance",
        "VAT Amount",
        "Net Amount",
        "Gross Amount",
        "Current Year Debit",
        "Current Year Credit",
        "Prior Year Debit",
        "Prior Year Credit",
    }
)
STREAMLIT_MONEY_NUMBER_FORMAT = "%,.2f"

# VAT rate choices shown in Client Setup and the transaction editor
VAT_RATES_BY_JURISDICTION = {
    "Ireland": [NO_VAT, "0%", "9%", "13.5%", "23%"],
    "United Kingdom": [NO_VAT, "0%", "5%", "20%"],
    "Hong Kong": [NO_VAT],
    "Mainland China": [NO_VAT, "0%", "1%", "3%", "6%", "9%", "13%"],
}

# Recommended default VAT rates by jurisdiction and client type (guidance only)
RECOMMENDED_VAT_BY_JURISDICTION = {
    "Ireland": {
        "General Service Business": "23%",
        "Consultant / Freelancer": "23%",
        "E-commerce / Shopify": "23%",
        "Retail / Shop": "23%",
        "Restaurant / Café": "13.5%",
        "Hotel / Accommodation": "13.5%",
        "Construction": "23%",
        "Property Rental": NO_VAT,
        "S-Corp / Owner-managed Business": "23%",
        "Holding / Investment Company": NO_VAT,
        "Nonprofit": NO_VAT,
        "Other": "23%",
    },
    "United Kingdom": {
        "General Service Business": "20%",
        "Consultant / Freelancer": "20%",
        "E-commerce / Shopify": "20%",
        "Retail / Shop": "20%",
        "Restaurant / Café": "20%",
        "Hotel / Accommodation": "20%",
        "Construction": "20%",
        "Property Rental": NO_VAT,
        "S-Corp / Owner-managed Business": "20%",
        "Holding / Investment Company": NO_VAT,
        "Nonprofit": NO_VAT,
        "Other": "20%",
    },
    "Mainland China": {
        "General Service Business": "6%",
        "Consultant / Freelancer": "6%",
        "E-commerce / Shopify": "13%",
        "Retail / Shop": "13%",
        "Restaurant / Café": "6%",
        "Hotel / Accommodation": "6%",
        "Construction": "9%",
        "Property Rental": "9%",
        "S-Corp / Owner-managed Business": "6%",
        "Holding / Investment Company": NO_VAT,
        "Nonprofit": NO_VAT,
        "Other": "6%",
    },
}

# Working Trial Balance Master — single source of truth for WTB accounts.
# Loaded and validated from templates/default_wtb.xlsx (see modules/trial_balance.py).
WTB_MASTER = load_wtb_master()

# Only active accounts appear in the Account dropdown
ACTIVE_ACCOUNT_NAMES = WTB_MASTER.loc[
    WTB_MASTER["Active"] == "Yes", "Account Name"
].tolist()

# Account lookups built from the WTB Master
WTB_CODE_BY_ACCOUNT = dict(zip(WTB_MASTER["Account Name"], WTB_MASTER["Code"]))
WTB_CLASSIFICATION_BY_ACCOUNT = dict(
    zip(WTB_MASTER["Account Name"], WTB_MASTER["P&L / Balance Sheet"])
)
WTB_GROUP_BY_ACCOUNT = dict(
    zip(WTB_MASTER["Account Name"], WTB_MASTER["Account Group"])
)

TRANSACTION_TYPES = [
    "Income",
    "Expense",
    "Transfer",
    "Loan",
    "Capital Introduced",
    "Owner Drawings",
    "Payroll",
    "VAT",
    "Refund",
    "Other",
]

# Blank option lets Streamlit show an empty dropdown before the user chooses a value
ACCOUNT_OPTIONS = [""] + ACTIVE_ACCOUNT_NAMES
TRANSACTION_TYPE_OPTIONS = [""] + TRANSACTION_TYPES

# VAT rate suggestions use account and transaction type (not the client default for every row)
NO_VAT_ACCOUNTS_AND_TYPES = {
    "Owner Drawings",
    "Capital Introduced",
    "Director Loan",
    "Transfer",
    "Bank Charges",
    "Stripe Payouts",
    "Payroll",
    "Refund",
    "Stripe Fees",
}

DEFAULT_VAT_ACCOUNTS = {
    "Consulting Revenue",
    "Software Expense",
    "Office Supplies",
    "Professional Fees",
}

NEEDS_REVIEW = "Needs Review"

REVIEW_STATUSES = ["Pending", NEEDS_REVIEW, "Reviewed", "Query", "Approved"]

# Notes markers for amount data quality and skipped journal rows
NOTE_UNPARSEABLE_AMOUNT = "Unparseable amount"
NOTE_SKIPPED_ZERO_AMOUNT = "Zero amount — no journal entry posted"
NOTE_SKIPPED_UNPARSEABLE_AMOUNT = (
    "No journal entry posted — original amount could not be parsed"
)

# Columns shown on the Transactions sheet in the Excel working paper
TRANSACTIONS_EXPORT_COLUMNS = [
    "Transaction ID",
    "Date",
    "Vendor / Customer",
    "Description",
    "Reference",
    "Money In",
    "Money Out",
    "Amount",
    "Transaction Type",
    "Account",
    "VAT Rate",
    "VAT Amount",
    "Net Amount",
    "Review Status",
    "Notes",
]

# Working Trial Balance layout (professional firm format)
TRIAL_BALANCE_COLUMNS = [
    "Code",
    "Account Name",
    "P&L / Balance Sheet",
    "Current Year Debit",
    "Current Year Credit",
    "Prior Year Debit",
    "Prior Year Credit",
]

# Lucky Cookie professional standard transaction layout (fixed column order)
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

# Columns shown in the transaction editor (Transaction ID is kept in data but hidden)
EDITOR_VISIBLE_COLUMNS = [column for column in STANDARD_COLUMNS if column != "Transaction ID"]

# Columns the bookkeeper can edit during review
EDITABLE_TRANSACTION_COLUMNS = [
    "Vendor / Customer",
    "Invoice Number",
    "Reference",
    "Transaction Type",
    "Account",
    "VAT Rate",
    "Review Status",
    "Notes",
]

COLUMN_HINTS = {
    "date": ["date", "transaction date", "txn date", "posting date", "value date"],
    "description": ["description", "details", "narrative", "memo", "particulars"],
    "reference": ["reference", "ref", "transaction reference"],
    "vendor": ["vendor", "supplier", "customer", "vendor / customer", "payee"],
    "invoice": ["invoice number", "invoice no", "invoice #", "inv no", "invoice"],
    "balance": ["balance", "running balance", "account balance", "closing balance"],
    "amount": ["amount", "value", "transaction amount", "net"],
    "money_in": ["money in", "paid in", "deposits", "receipts"],
    "money_out": ["money out", "paid out", "payments", "withdrawals"],
    "debit": ["debit", "debits"],
    "credit": ["credit", "credits"],
}

AMOUNT_MODE_SINGLE = "Single Amount column"
AMOUNT_MODE_SPLIT = "Money In and Money Out columns"

# Stable client identifier for future Client Mapping Library records
CLIENT_ID_PATTERN = re.compile(r"^[a-z0-9_-]+$")


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------


def normalize_client_id(raw_client_id: str) -> str:
    """Trim whitespace, lowercase, and convert spaces to underscores."""
    return str(raw_client_id).strip().lower().replace(" ", "_")


def validate_client_id(client_id: str) -> str | None:
    """
    Return an error message for a normalised Client ID, or None when valid.

    Valid Client IDs contain only a-z, 0-9, underscore, and hyphen.
    """
    if client_id == "":
        return "Client ID is required."

    if not CLIENT_ID_PATTERN.fullmatch(client_id):
        return (
            "Client ID may only contain lowercase letters (a-z), numbers (0-9), "
            "underscores (_), and hyphens (-)."
        )

    return None


def load_uploaded_file(uploaded_file) -> pd.DataFrame:
    """Read an uploaded CSV or Excel file into a pandas DataFrame."""
    filename = uploaded_file.name.lower()

    if filename.endswith(".csv"):
        return pd.read_csv(uploaded_file)

    if filename.endswith((".xlsx", ".xls")):
        return pd.read_excel(uploaded_file)

    raise ValueError("Unsupported file type. Please upload a CSV or Excel file.")


def column_dropdown_options(columns: list[str]) -> list[str]:
    """Build dropdown choices: optional '(None)' plus every uploaded column."""
    return [NONE_COLUMN] + list(columns)


def guess_column(columns: list[str], hints: list[str]) -> str:
    """Try to match a likely column name from the upload."""
    normalized = {str(col).strip().lower(): col for col in columns}

    for hint in hints:
        if hint in normalized:
            return normalized[hint]

    return NONE_COLUMN


def column_select_index(columns: list[str], selected_column: str) -> int:
    """Return the dropdown index for a selected column name."""
    options = column_dropdown_options(columns)
    return options.index(selected_column) if selected_column in options else 0


def detect_amount_mapping(columns: list[str]) -> dict:
    """
    Automatically detect how amounts are stored in the uploaded file.

    Priority:
    1. Money In + Money Out columns
    2. Debit + Credit columns (Credit → Money In, Debit → Money Out)
    3. Single Amount column
    """
    money_in_column = guess_column(columns, COLUMN_HINTS["money_in"])
    money_out_column = guess_column(columns, COLUMN_HINTS["money_out"])

    if money_in_column != NONE_COLUMN and money_out_column != NONE_COLUMN:
        return {
            "amount_mode": AMOUNT_MODE_SPLIT,
            "amount_column": NONE_COLUMN,
            "money_in_column": money_in_column,
            "money_out_column": money_out_column,
        }

    debit_column = guess_column(columns, COLUMN_HINTS["debit"])
    credit_column = guess_column(columns, COLUMN_HINTS["credit"])

    if debit_column != NONE_COLUMN and credit_column != NONE_COLUMN:
        return {
            "amount_mode": AMOUNT_MODE_SPLIT,
            "amount_column": NONE_COLUMN,
            "money_in_column": credit_column,
            "money_out_column": debit_column,
        }

    amount_column = guess_column(columns, COLUMN_HINTS["amount"])
    if amount_column != NONE_COLUMN:
        return {
            "amount_mode": AMOUNT_MODE_SINGLE,
            "amount_column": amount_column,
            "money_in_column": NONE_COLUMN,
            "money_out_column": NONE_COLUMN,
        }

    return {
        "amount_mode": AMOUNT_MODE_SPLIT,
        "amount_column": NONE_COLUMN,
        "money_in_column": money_in_column,
        "money_out_column": money_out_column,
    }


def validate_column_mapping(
    date_column: str,
    description_column: str,
    amount_mode: str,
    amount_column: str,
    money_in_column: str,
    money_out_column: str,
) -> list[str]:
    """Return a list of required mapping fields that are still missing."""
    missing_fields = []

    if date_column == NONE_COLUMN:
        missing_fields.append("Date")

    if description_column == NONE_COLUMN:
        missing_fields.append("Description")

    if amount_mode == AMOUNT_MODE_SINGLE:
        if amount_column == NONE_COLUMN:
            missing_fields.append("Amount")
    else:
        if money_in_column == NONE_COLUMN:
            missing_fields.append("Money In")
        if money_out_column == NONE_COLUMN:
            missing_fields.append("Money Out")

    return missing_fields


def display_name_for_mapping(selected_column: str) -> str:
    """Show '(None)' clearly in the import mapping summary."""
    return selected_column if selected_column != NONE_COLUMN else "(None)"


def build_mapping_summary(
    date_column: str,
    description_column: str,
    reference_column: str,
    vendor_column: str,
    invoice_column: str,
    amount_mode: str,
    amount_column: str,
    money_in_column: str,
    money_out_column: str,
    balance_column: str,
) -> str:
    """Build the text summary shown before Apply Column Mapping."""
    summary_lines = [
        f"Date: {display_name_for_mapping(date_column)}",
        f"Description: {display_name_for_mapping(description_column)}",
        f"Reference: {display_name_for_mapping(reference_column)}",
        f"Vendor / Customer: {display_name_for_mapping(vendor_column)}",
        f"Invoice Number: {display_name_for_mapping(invoice_column)}",
    ]

    if amount_mode == AMOUNT_MODE_SINGLE:
        summary_lines.append(f"Amount: {display_name_for_mapping(amount_column)}")
    else:
        summary_lines.extend(
            [
                f"Money In: {display_name_for_mapping(money_in_column)}",
                f"Money Out: {display_name_for_mapping(money_out_column)}",
            ]
        )

    summary_lines.append(f"Balance: {display_name_for_mapping(balance_column)}")
    return "\n".join(summary_lines)


def get_vat_rate_options(jurisdiction: str, vat_registered: str) -> list[str]:
    """Return VAT rate choices for Client Setup and transaction editing."""
    if vat_registered == "No":
        return [NO_VAT]

    return VAT_RATES_BY_JURISDICTION.get(jurisdiction, [NO_VAT])


def recommend_default_vat_rate(client_type: str, jurisdiction: str) -> str:
    """
    Suggest a default VAT rate based on client type and jurisdiction.

    This is a bookkeeping recommendation only — the user can still override it.
    """
    if jurisdiction == "Hong Kong":
        return NO_VAT

    jurisdiction_rates = RECOMMENDED_VAT_BY_JURISDICTION.get(jurisdiction, {})
    return jurisdiction_rates.get(client_type, NO_VAT)


def currency_symbol(currency_label: str) -> str:
    """Extract the display symbol from a label such as 'EUR (€)'."""
    if "(" in currency_label and ")" in currency_label:
        return currency_label.split("(")[1].split(")")[0]
    return ""


def currency_aware_column_label(column_name: str, currency_label: str) -> str:
    """Return a monetary header with the selected currency symbol exactly once."""
    if column_name not in MONETARY_COLUMN_NAMES:
        return column_name
    symbol = currency_symbol(currency_label)
    return f"{column_name} ({symbol})" if symbol else column_name


def monetary_column_config(
    columns: list[str] | pd.Index,
    currency_label: str,
) -> dict[str, Any]:
    """Configure numeric monetary columns for display without changing their values."""
    return {
        column: st.column_config.NumberColumn(
            currency_aware_column_label(column, currency_label),
            format=STREAMLIT_MONEY_NUMBER_FORMAT,
        )
        for column in columns
        if column in MONETARY_COLUMN_NAMES
    }


def format_monetary_display(value: float | int) -> str:
    """Format a monetary value for presentation without a currency symbol."""
    return f"{value:,.2f}"


def format_money(amount: float, currency_label: str) -> str:
    """Format a number with the client currency symbol for Streamlit metrics."""
    symbol = currency_symbol(currency_label)
    return f"{symbol}{amount:,.2f}"


def excel_currency_format(currency_label: str) -> str:
    """Return the XlsxWriter number format for the selected currency."""
    return EXCEL_CURRENCY_FORMATS.get(currency_label, "#,##0.00")


def series_from_mapping(raw_df: pd.DataFrame, selected_column: str, fill_value="") -> pd.Series:
    """Return a dataframe column, or a blank series when '(None)' is selected."""
    if selected_column == NONE_COLUMN:
        return pd.Series([fill_value] * len(raw_df), index=raw_df.index)

    return raw_df[selected_column]


def parse_amount_value(value) -> float | None:
    """
    Parse a money value from uploads and spreadsheets.

    Returns:
    - 0.0 for blank cells (a legitimate zero, not an error)
    - the parsed number for valid values
    - None for non-blank values that cannot be parsed (data quality issue)

    Supported formats include:
    - plain numbers and currency symbols: "€1,230.00"
    - comma thousands: "1,230.00"
    - parentheses negatives: "(500.00)"
    - DR / CR suffixes: "500.00 DR" (negative), "500.00 CR" (positive)
    - European-style numbers: "1.230,00"
    """
    if value is None:
        return 0.0

    try:
        if pd.isna(value):
            return 0.0
    except (TypeError, ValueError):
        pass

    if isinstance(value, (int, float)):
        return float(value)

    cleaned = str(value).strip()
    if cleaned == "" or cleaned.lower() in {"nan", "none"}:
        return 0.0

    negative = False

    # Parentheses negatives: (500.00) → -500.00
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1].strip()

    # DR / CR suffixes: DR = money out (negative), CR = money in (positive)
    upper = cleaned.upper()
    if upper.endswith(("DR", "CR")) and len(cleaned) > 2:
        if upper.endswith("DR"):
            negative = True
        cleaned = cleaned[:-2].strip()

    # Remove common currency symbols and spacing before converting to a number
    for symbol in ["HK$", "CNY", "€", "£", "$", "¥"]:
        cleaned = cleaned.replace(symbol, "")
    cleaned = cleaned.replace(" ", "").strip()

    if cleaned == "":
        return None

    # Normalise thousands / decimal separators
    if "." in cleaned and "," in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            # European style: dot thousands, comma decimal ("1.230,00")
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            # Anglo style: comma thousands ("1,230.00")
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        if re.fullmatch(r"[-+]?\d+,\d{1,2}", cleaned):
            # Single decimal comma ("1230,50")
            cleaned = cleaned.replace(",", ".")
        else:
            # Comma thousands ("1,230") and legacy fallback behaviour
            cleaned = cleaned.replace(",", "")

    numeric_value = pd.to_numeric(cleaned, errors="coerce")
    if pd.isna(numeric_value):
        return None

    parsed = float(numeric_value)
    return -parsed if negative else parsed


def clean_numeric_amount(value) -> float:
    """
    Safely convert a money value to a float for sums and ledger maths.

    Blank and unparseable values both return 0.0 so downstream numeric
    behaviour is unchanged — use parse_amount_value() to detect genuinely
    unparseable values as data quality issues.
    """
    parsed = parse_amount_value(value)
    return 0.0 if parsed is None else parsed


def clean_numeric_series(series: pd.Series) -> pd.Series:
    """Apply clean_numeric_amount() to every value in a pandas Series."""
    return series.apply(clean_numeric_amount)


def safe_numeric_series(raw_df: pd.DataFrame, selected_column: str) -> pd.Series:
    """Convert a mapped column to numbers and replace blanks with 0."""
    if selected_column == NONE_COLUMN:
        return pd.Series([0.0] * len(raw_df), index=raw_df.index)

    return clean_numeric_series(raw_df[selected_column])


def append_note(existing_note, new_note: str) -> str:
    """Append a note to an existing Notes value without losing prior text."""
    existing = "" if is_blank_value(existing_note) else str(existing_note).strip()
    if not existing:
        return new_note
    if new_note in existing:
        return existing
    return f"{existing}; {new_note}"


def detect_unparseable_amounts(
    raw_data: pd.DataFrame,
    column_by_field: dict[str, str],
) -> list[dict]:
    """
    Find non-blank amount values that cannot be parsed in mapped columns.

    column_by_field maps a field label (e.g. "Amount", "Money In") to the
    selected upload column, using '(None)' for unmapped fields.

    Returns one issue per bad cell:
    {"field": label, "column": upload column, "file_row": Excel-style row
    number including the header, "value": the original text}.
    """
    issues = []

    for field_label, column in column_by_field.items():
        if column == NONE_COLUMN:
            continue

        for position, value in enumerate(raw_data[column].tolist()):
            if parse_amount_value(value) is None:
                issues.append(
                    {
                        "field": field_label,
                        "column": column,
                        "file_row": position + 2,
                        "value": str(value),
                    }
                )

    return issues


def flag_unparseable_amount_rows(
    transactions: pd.DataFrame,
    issues: list[dict],
) -> pd.DataFrame:
    """
    Mark transactions whose amount values could not be parsed.

    Affected rows keep their 0.00 amounts but are flagged Needs Review with
    a note preserving the original value, so they never vanish silently.
    """
    updated = transactions.copy()

    for issue in issues:
        position = issue["file_row"] - 2
        index = updated.index[position]
        note = (
            f"{NOTE_UNPARSEABLE_AMOUNT} '{issue['value']}' in "
            f"{issue['field']} column — treated as 0.00"
        )
        updated.at[index, "Notes"] = append_note(updated.at[index, "Notes"], note)
        updated.at[index, "Review Status"] = NEEDS_REVIEW

    return updated


def generate_transaction_ids(count: int) -> list[str]:
    """Create sequential transaction IDs such as TX000001, TX000002, ..."""
    return [f"TX{index:06d}" for index in range(1, count + 1)]


def balance_series_from_mapping(raw_df: pd.DataFrame, selected_column: str) -> pd.Series:
    """Map an optional bank balance column, leaving blanks when not selected."""
    if selected_column == NONE_COLUMN:
        return pd.Series([""] * len(raw_df), index=raw_df.index)

    return clean_numeric_series(raw_df[selected_column])


def build_standardised_dataframe(
    raw_data: pd.DataFrame,
    date_column: str,
    description_column: str,
    reference_column: str,
    vendor_column: str,
    invoice_column: str,
    balance_column: str,
    amount_mode: str,
    amount_column: str,
    money_in_column: str,
    money_out_column: str,
    client_setup: dict,
) -> pd.DataFrame:
    """
    Convert the raw upload into Lucky Cookie's standard transaction layout.

    Every imported row becomes a full professional transaction record with
    client defaults applied for currency, VAT, and review status.
    """
    row_count = len(raw_data)
    standardised = pd.DataFrame()

    standardised["Transaction ID"] = generate_transaction_ids(row_count)
    standardised["Date"] = series_from_mapping(raw_data, date_column)
    standardised["Vendor / Customer"] = series_from_mapping(raw_data, vendor_column)
    standardised["Description"] = series_from_mapping(raw_data, description_column)
    standardised["Invoice Number"] = series_from_mapping(raw_data, invoice_column)
    standardised["Reference"] = series_from_mapping(raw_data, reference_column)

    if amount_mode == AMOUNT_MODE_SINGLE:
        amount = safe_numeric_series(raw_data, amount_column)
        standardised["Money In"] = amount.where(amount > 0, 0)
        standardised["Money Out"] = amount.where(amount < 0, 0).abs()
        standardised["Amount"] = amount
    else:
        money_in = safe_numeric_series(raw_data, money_in_column)
        money_out = safe_numeric_series(raw_data, money_out_column)
        standardised["Money In"] = money_in
        standardised["Money Out"] = money_out
        standardised["Amount"] = money_in - money_out

    standardised["Bank Balance"] = balance_series_from_mapping(raw_data, balance_column)
    standardised["Currency"] = client_setup.get("currency", "EUR (€)")
    standardised["Exchange Rate"] = 1.0000
    standardised["Transaction Type"] = ""
    standardised["Account"] = ""
    standardised["VAT Jurisdiction"] = client_setup.get("jurisdiction", "")
    standardised["VAT Rate"] = ""
    standardised["VAT Amount"] = 0.0
    standardised["Net Amount"] = 0.0
    standardised["Debit Account"] = ""
    standardised["Credit Account"] = ""
    standardised["Review Status"] = "Pending"
    standardised["Rule Applied"] = "No"
    standardised["Notes"] = ""

    return standardised[STANDARD_COLUMNS]


def parse_vat_rate_percent(vat_rate) -> float:
    """
    Convert a VAT rate label into a decimal multiplier.

    Examples:
    - '23%' → 0.23
    - '0%' or 'No VAT' → 0.0
    """
    if pd.isna(vat_rate):
        return 0.0

    cleaned = str(vat_rate).strip()
    if cleaned in {NO_VAT, "0%", ""}:
        return 0.0

    if cleaned.endswith("%"):
        return float(cleaned.rstrip("%")) / 100

    return 0.0


def calculate_vat_amounts(transactions: pd.DataFrame) -> pd.DataFrame:
    """
    Auto-calculate VAT Amount and Net Amount for every transaction row.

    Gross Amount = absolute value of Amount

    If VAT Rate is 'No VAT' or '0%':
        VAT Amount = 0
        Net Amount = Gross Amount

    If VAT Rate is greater than 0%:
        Net Amount = Gross Amount / (1 + VAT Rate)
        VAT Amount = Gross Amount - Net Amount

    All results are stored as positive numbers rounded to 2 decimal places.
    """
    updated = transactions.copy()
    vat_amounts = []
    net_amounts = []

    for _, row in updated.iterrows():
        amount = clean_numeric_amount(row["Amount"])
        gross_amount = abs(amount)
        vat_rate_decimal = parse_vat_rate_percent(row.get("VAT Rate", NO_VAT))

        if vat_rate_decimal == 0:
            net_amount = gross_amount
            vat_amount = 0.0
        else:
            net_amount = gross_amount / (1 + vat_rate_decimal)
            vat_amount = gross_amount - net_amount

        net_amounts.append(round(net_amount, 2))
        vat_amounts.append(round(vat_amount, 2))

    updated["Net Amount"] = net_amounts
    updated["VAT Amount"] = vat_amounts
    return updated


def is_blank_value(value) -> bool:
    """Return True when a cell is empty, None, or NaN."""
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return str(value).strip() == ""


def is_default_review_status(value) -> bool:
    """Return True when review status has not yet been set by the user."""
    return is_blank_value(value) or str(value).strip() == "Pending"


def suggest_transaction_from_text(description: str, vendor: str) -> dict:
    """
    Suggest Transaction Type and Account from Description and Vendor text.

    Returns a dictionary with:
    - transaction_type
    - account
    - review_status (optional)
    """
    combined = f"{description} {vendor}".lower()

    if "stripe payout" in combined:
        return {"transaction_type": "Income", "account": "Stripe Payouts"}

    if "stripe fee" in combined or "processing fee" in combined:
        return {"transaction_type": "Expense", "account": "Stripe Fees"}

    if any(keyword in combined for keyword in ["google", "workspace", "software", "subscription"]):
        return {"transaction_type": "Expense", "account": "Software Expense"}

    if any(keyword in combined for keyword in ["tesco", "office supplies", "supplies"]):
        return {"transaction_type": "Expense", "account": "Office Supplies"}

    if "office rent" in combined or "rent" in combined:
        return {
            "transaction_type": "Expense",
            "account": "Office Rent",
            "review_status": NEEDS_REVIEW,
        }

    if "bank charge" in combined or "service charge" in combined:
        return {"transaction_type": "Expense", "account": "Bank Charges"}

    if "owner drawings" in combined or "drawings" in combined:
        return {"transaction_type": "Owner Drawings", "account": "Owner Drawings"}

    if "director loan" in combined:
        return {"transaction_type": "Loan", "account": "Director Loan"}

    if "capital introduced" in combined:
        return {"transaction_type": "Capital Introduced", "account": "Capital Introduced"}

    if any(keyword in combined for keyword in ["consulting", "invoice", "client payment"]):
        return {"transaction_type": "Income", "account": "Consulting Revenue"}

    return {
        "transaction_type": "Other",
        "account": "Suspense",
        "review_status": NEEDS_REVIEW,
    }


def apply_transaction_suggestions(transactions: pd.DataFrame) -> pd.DataFrame:
    """
    Fill blank Transaction Type and Account cells using keyword rules.

    Only blank values are changed — user edits are never overwritten.
    """
    updated = transactions.copy()

    for index, row in updated.iterrows():
        account_blank = is_blank_value(row.get("Account", ""))
        transaction_type_blank = is_blank_value(row.get("Transaction Type", ""))

        if not account_blank and not transaction_type_blank:
            continue

        description = str(row.get("Description", "") or "")
        vendor = str(row.get("Vendor / Customer", "") or "")
        suggestion = suggest_transaction_from_text(description, vendor)

        if transaction_type_blank:
            updated.at[index, "Transaction Type"] = suggestion["transaction_type"]

        if account_blank:
            updated.at[index, "Account"] = suggestion["account"]

        suggested_review_status = suggestion.get("review_status")
        if suggested_review_status and is_default_review_status(row.get("Review Status", "")):
            updated.at[index, "Review Status"] = suggested_review_status

        # Keep the mapping engine's source label when only Transaction Type
        # was filled here — the Account itself came from the Mapping Library
        current_rule = str(row.get("Rule Applied", "")).strip()
        if current_rule not in {RULE_APPLIED_CLIENT_MAPPING, RULE_APPLIED_GLOBAL_MAPPING}:
            updated.at[index, "Rule Applied"] = "Yes"

    return updated


def suggest_vat_rate(account, transaction_type, default_vat_rate: str) -> str:
    """
    Suggest a VAT rate from the account and transaction type.

    No VAT for certain accounts and transaction types.
    Default VAT rate for common revenue and expense accounts.
    Office Rent and Suspense always use No VAT.
    """
    account_name = "" if is_blank_value(account) else str(account).strip()
    tx_type = "" if is_blank_value(transaction_type) else str(transaction_type).strip()

    if account_name in {"Office Rent", "Suspense"}:
        return NO_VAT

    if account_name in NO_VAT_ACCOUNTS_AND_TYPES or tx_type in NO_VAT_ACCOUNTS_AND_TYPES:
        return NO_VAT

    if account_name in DEFAULT_VAT_ACCOUNTS:
        return default_vat_rate

    return NO_VAT


def apply_vat_rate_suggestions(
    transactions: pd.DataFrame,
    client_setup: dict,
) -> pd.DataFrame:
    """
    Suggest VAT rates from account and transaction type.

    Skips rows where the user has already changed VAT Rate manually.
    Office Rent and Suspense are flagged for review.
    """
    updated = transactions.copy()
    manual_ids = set(st.session_state.get("manual_vat_transaction_ids", []))
    default_vat_rate = client_setup.get("default_vat_rate", NO_VAT)

    for index, row in updated.iterrows():
        transaction_id = row.get("Transaction ID", "")
        if transaction_id in manual_ids:
            continue

        account_name = "" if is_blank_value(row.get("Account", "")) else str(row["Account"]).strip()
        suggested_rate = suggest_vat_rate(
            row.get("Account", ""),
            row.get("Transaction Type", ""),
            default_vat_rate,
        )
        updated.at[index, "VAT Rate"] = suggested_rate

        if account_name in {"Office Rent", "Suspense"} and is_default_review_status(
            row.get("Review Status", "")
        ):
            updated.at[index, "Review Status"] = NEEDS_REVIEW

    return updated


def track_manual_vat_edits(
    previous_transactions: pd.DataFrame,
    updated_transactions: pd.DataFrame,
) -> None:
    """Remember transaction rows where the user changed VAT Rate in the editor."""
    manual_ids = set(st.session_state.get("manual_vat_transaction_ids", []))
    previous_rates = previous_transactions.set_index("Transaction ID")["VAT Rate"]

    for _, row in updated_transactions.iterrows():
        transaction_id = row["Transaction ID"]
        if transaction_id not in previous_rates.index:
            continue

        previous_rate = str(previous_rates[transaction_id]).strip()
        updated_rate = str(row["VAT Rate"]).strip()

        if previous_rate != updated_rate:
            manual_ids.add(transaction_id)

    st.session_state.manual_vat_transaction_ids = list(manual_ids)


def normalize_selectbox_value(value, allowed_options: list) -> str:
    """
    Keep dropdown values only when they appear in the options list.

    Streamlit select boxes fail when a cell contains an unknown value.
    """
    if is_blank_value(value):
        return ""

    text_value = str(value).strip()
    if text_value in allowed_options:
        return text_value

    return ""


def prepare_transactions_for_editor(
    transactions: pd.DataFrame,
    vat_rate_options: list[str] | None = None,
) -> pd.DataFrame:
    """Prepare Step 3 table rows so dropdown columns work in the data editor."""
    prepared = transactions[EDITOR_VISIBLE_COLUMNS].copy()

    prepared["Transaction Type"] = prepared["Transaction Type"].apply(
        lambda value: normalize_selectbox_value(value, TRANSACTION_TYPE_OPTIONS)
    )
    prepared["Account"] = prepared["Account"].apply(
        lambda value: normalize_selectbox_value(value, ACCOUNT_OPTIONS)
    )

    if vat_rate_options is not None:
        vat_dropdown_options = (
            vat_rate_options
            if "" in vat_rate_options
            else [""] + vat_rate_options
        )
        prepared["VAT Rate"] = prepared["VAT Rate"].apply(
            lambda value: normalize_selectbox_value(value, vat_dropdown_options)
        )

    return prepared


def apply_edited_transactions(
    original_transactions: pd.DataFrame,
    edited_visible: pd.DataFrame,
) -> pd.DataFrame:
    """Merge editor changes back into the full standard transaction model."""
    merged = edited_visible.copy()
    merged.insert(0, "Transaction ID", original_transactions["Transaction ID"].values)
    return merged[STANDARD_COLUMNS]


def resolve_account(account) -> str:
    """Use Suspense when no account has been selected."""
    if pd.isna(account) or str(account).strip() == "":
        return "Suspense"
    return str(account).strip()


def apply_posting_accounts(transactions: pd.DataFrame) -> pd.DataFrame:
    """
    Fill Debit Account and Credit Account on each transaction row.

    Rules:
    - Amount > 0  → Debit Bank, Credit Account
    - Amount < 0  → Debit Account, Credit Bank
    - Empty account → use Suspense
    """
    updated = transactions.copy()

    for index, row in updated.iterrows():
        amount = clean_numeric_amount(row["Amount"])
        account = resolve_account(row.get("Account", ""))

        debit_account = ""
        credit_account = ""

        if amount > 0:
            debit_account = "Bank"
            credit_account = account
        elif amount < 0:
            debit_account = account
            credit_account = "Bank"

        updated.at[index, "Debit Account"] = debit_account
        updated.at[index, "Credit Account"] = credit_account

    return updated


def generate_journal_entries(transactions: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Build journal entries in proper double-entry format using gross amounts only.

    Each transaction creates TWO journal lines with the same Entry No.:

    Receipt (Amount > 0):
        Dr Bank — gross amount
        Cr selected account — gross amount

    Payment (Amount < 0):
        Dr selected account — gross amount
        Cr Bank — gross amount

    VAT is not posted here. VAT Rate / VAT Amount / Net Amount stay on
  the Transactions sheet for a future VAT Return module.
    """
    journal_columns = [
        "Entry No.",
        "Transaction ID",
        "Date",
        "Reference",
        "Description",
        "Account",
        "Debit",
        "Credit",
        "VAT Amount",
        "Net Amount",
        "Gross Amount",
    ]

    def append_journal_line(
        journal_rows: list,
        shared_fields: dict,
        account: str,
        debit,
        credit,
        gross_amount: float,
        show_gross: bool,
    ) -> None:
        """Add one journal line with either a debit or a credit amount."""
        journal_rows.append(
            {
                **shared_fields,
                "Account": account,
                "Debit": debit,
                "Credit": credit,
                "VAT Amount": "",
                "Net Amount": "",
                "Gross Amount": gross_amount if show_gross else "",
            }
        )

    # Refresh transaction VAT columns for the Transactions sheet only
    updated = calculate_vat_amounts(transactions)
    updated = apply_posting_accounts(updated)
    journal_rows = []
    entry_number = 0

    for index, row in updated.iterrows():
        amount = clean_numeric_amount(row["Amount"])
        account = resolve_account(row.get("Account", ""))
        gross_amount = round(abs(amount), 2)

        if gross_amount == 0:
            # Skipped rows stay visible: mark unparseable-amount rows
            # differently from legitimate zero-amount rows
            existing_notes = "" if is_blank_value(row.get("Notes")) else str(row["Notes"])
            if NOTE_UNPARSEABLE_AMOUNT in existing_notes:
                skip_note = NOTE_SKIPPED_UNPARSEABLE_AMOUNT
            else:
                skip_note = NOTE_SKIPPED_ZERO_AMOUNT
            updated.at[index, "Notes"] = append_note(row.get("Notes"), skip_note)
            continue

        entry_number += 1
        shared_fields = {
            "Entry No.": entry_number,
            "Transaction ID": row.get("Transaction ID", ""),
            "Date": row.get("Date", ""),
            "Reference": row.get("Reference", ""),
            "Description": row.get("Description", ""),
        }

        if amount > 0:
            append_journal_line(
                journal_rows, shared_fields, "Bank", gross_amount, "", gross_amount, True
            )
            append_journal_line(
                journal_rows, shared_fields, account, "", gross_amount, gross_amount, False
            )
        elif amount < 0:
            append_journal_line(
                journal_rows, shared_fields, account, gross_amount, "", gross_amount, True
            )
            append_journal_line(
                journal_rows, shared_fields, "Bank", "", gross_amount, gross_amount, False
            )

    journal_entries = pd.DataFrame(journal_rows, columns=journal_columns)
    return updated, journal_entries


def generate_general_ledger(journal_entries: pd.DataFrame) -> pd.DataFrame:
    """
    Build a General Ledger from journal entries.

    Each journal line already has one account with either a debit or a credit.
    Running balance is calculated per account as: Previous Balance + Debit − Credit
    """
    gl_columns = [
        "Date",
        "Entry No.",
        "Transaction ID",
        "Reference",
        "Description",
        "Account",
        "Debit",
        "Credit",
        "Running Balance",
    ]

    if journal_entries.empty:
        return pd.DataFrame(columns=gl_columns)

    sorted_journal = journal_entries.copy()
    sorted_journal["Date"] = pd.to_datetime(sorted_journal["Date"], errors="coerce")
    sorted_journal["Debit"] = clean_numeric_series(sorted_journal["Debit"])
    sorted_journal["Credit"] = clean_numeric_series(sorted_journal["Credit"])
    sorted_journal = sorted_journal.sort_values(
        ["Date", "Entry No.", "Transaction ID"],
        na_position="last",
    )

    ledger_line_pool = []
    all_accounts = set()

    for _, journal_row in sorted_journal.iterrows():
        account = str(journal_row.get("Account", "")).strip()
        if not account:
            continue

        debit_amount = round(float(journal_row["Debit"]), 2)
        credit_amount = round(float(journal_row["Credit"]), 2)

        all_accounts.add(account)
        ledger_line_pool.append(
            {
                "Date": journal_row["Date"],
                "Entry No.": journal_row.get("Entry No.", ""),
                "Transaction ID": journal_row.get("Transaction ID", ""),
                "Reference": journal_row.get("Reference", ""),
                "Description": journal_row.get("Description", ""),
                "Account": account,
                "Debit": debit_amount,
                "Credit": credit_amount,
            }
        )

    general_ledger_rows = []

    for account in sorted(all_accounts):
        account_lines = [line for line in ledger_line_pool if line["Account"] == account]
        account_lines.sort(
            key=lambda line: (
                line["Date"] if pd.notna(line["Date"]) else pd.Timestamp.max,
                line["Entry No."],
                line["Transaction ID"],
            )
        )

        running_balance = 0.0
        for line in account_lines:
            running_balance = round(running_balance + line["Debit"] - line["Credit"], 2)
            general_ledger_rows.append(
                {
                    **line,
                    "Running Balance": running_balance,
                }
            )

    return pd.DataFrame(general_ledger_rows, columns=gl_columns)


def trial_balance_code_sort_key(code: str) -> tuple:
    """
    Sort account codes in accounting order.

    Examples: 1000, 1000.1, 1000.2, 1200.10, 2200.1, 5000.3
    """
    parts = str(code).strip().split(".")
    major = int(parts[0])
    minor = int(parts[1]) if len(parts) > 1 else 0
    return (major, minor)


def get_trial_balance_account_details(account_name: str) -> dict:
    """
    Look up the Working Trial Balance code and classification for an account.

    Raises ValueError when the account does not exist in the WTB Master —
    unknown GL accounts must never receive a guessed fallback code.
    """
    cleaned_name = str(account_name).strip()
    if cleaned_name in WTB_CODE_BY_ACCOUNT:
        return {
            "code": WTB_CODE_BY_ACCOUNT[cleaned_name],
            "classification": WTB_CLASSIFICATION_BY_ACCOUNT[cleaned_name],
            "account_group": WTB_GROUP_BY_ACCOUNT[cleaned_name],
        }

    raise ValueError(
        f"Account '{cleaned_name}' exists in the General Ledger but was not found "
        "in the WTB Master (templates/default_wtb.xlsx). "
        "Add it to the WTB Master before generating the Trial Balance."
    )


def generate_trial_balance(general_ledger: pd.DataFrame) -> pd.DataFrame:
    """
    Build a Working Trial Balance from the General Ledger.

    Flow: Transactions → Journal Entries → General Ledger → Trial Balance

    Current year balances = total debits minus total credits per account.
    Prior year columns are left blank for now.
    Uses gross-only GL balances. VAT is not posted separately in the TB.

    Raises ValueError when a GL account is not defined in the WTB Master.
    """
    if general_ledger.empty:
        return pd.DataFrame(columns=TRIAL_BALANCE_COLUMNS)

    grouped = general_ledger.groupby("Account", as_index=False).agg(
        **{"Total Debit": ("Debit", "sum")},
        **{"Total Credit": ("Credit", "sum")},
    )

    trial_balance_rows = []

    for _, account_row in grouped.iterrows():
        account_name = str(account_row["Account"]).strip()
        account_details = get_trial_balance_account_details(account_name)
        total_debit = round(float(account_row["Total Debit"]), 2)
        total_credit = round(float(account_row["Total Credit"]), 2)
        net_balance = round(total_debit - total_credit, 2)

        if net_balance == 0:
            continue

        current_year_debit = ""
        current_year_credit = ""

        if net_balance > 0:
            current_year_debit = net_balance
        else:
            current_year_credit = abs(net_balance)

        trial_balance_rows.append(
            {
                "Code": account_details["code"],
                "Account Name": account_name,
                "P&L / Balance Sheet": account_details["classification"],
                "Current Year Debit": current_year_debit,
                "Current Year Credit": current_year_credit,
                "Prior Year Debit": "",
                "Prior Year Credit": "",
            }
        )

    trial_balance_rows.sort(
        key=lambda row: (
            trial_balance_code_sort_key(row["Code"]),
            row["Account Name"],
        )
    )

    return pd.DataFrame(trial_balance_rows, columns=TRIAL_BALANCE_COLUMNS)


def validate_trial_balance(trial_balance: pd.DataFrame) -> dict:
    """Check whether current year debits equal current year credits."""
    total_prior_year_debit = round(
        clean_numeric_series(trial_balance["Prior Year Debit"]).sum(),
        2,
    )
    total_prior_year_credit = round(
        clean_numeric_series(trial_balance["Prior Year Credit"]).sum(),
        2,
    )
    total_current_year_debit = round(
        clean_numeric_series(trial_balance["Current Year Debit"]).sum(),
        2,
    )
    total_current_year_credit = round(
        clean_numeric_series(trial_balance["Current Year Credit"]).sum(),
        2,
    )
    difference = round(abs(total_current_year_debit - total_current_year_credit), 2)

    return {
        "total_prior_year_debit": total_prior_year_debit,
        "total_prior_year_credit": total_prior_year_credit,
        "total_current_year_debit": total_current_year_debit,
        "total_current_year_credit": total_current_year_credit,
        "difference": difference,
        "balanced": total_current_year_debit == total_current_year_credit,
    }


def show_trial_balance_validation(validation: dict, client_setup: dict) -> None:
    """Display current year trial balance totals and whether the books balance."""
    currency_label = client_setup.get("currency", "EUR (€)")

    total_col_1, total_col_2 = st.columns(2)
    total_col_1.metric(
        "Total Current Year Debit",
        format_money(validation["total_current_year_debit"], currency_label),
    )
    total_col_2.metric(
        "Total Current Year Credit",
        format_money(validation["total_current_year_credit"], currency_label),
    )

    if validation["balanced"]:
        st.success("✅ Trial Balance Balanced")
    else:
        st.error("❌ Trial Balance Out of Balance")
        st.write(
            f"Difference: {format_money(validation['difference'], currency_label)}"
        )


def is_unassigned_account(account) -> bool:
    """True when a transaction still needs review or is in Suspense."""
    if pd.isna(account) or str(account).strip() == "":
        return True
    return str(account).strip() == "Suspense"


def build_summary_metrics(transactions: pd.DataFrame) -> dict:
    """Calculate headline numbers shown at the top of the Summary sheet."""
    money_in = clean_numeric_series(transactions["Money In"]).sum()
    money_out = clean_numeric_series(transactions["Money Out"]).sum()
    total_net_amount = clean_numeric_series(transactions["Net Amount"]).sum()
    total_vat_amount = clean_numeric_series(transactions["VAT Amount"]).sum()

    return {
        "total_money_in": money_in,
        "total_money_out": money_out,
        "net_movement": money_in - money_out,
        "total_net_amount": total_net_amount,
        "total_vat_amount": total_vat_amount,
        "transaction_count": len(transactions),
        "uncategorized_count": transactions["Account"].apply(is_unassigned_account).sum(),
    }


def build_account_summary(transactions: pd.DataFrame) -> pd.DataFrame:
    """Group transactions by account for the Summary breakdown table."""
    grouped_source = transactions.copy()
    grouped_source["Gross Amount"] = clean_numeric_series(grouped_source["Amount"]).abs()
    grouped_source["Net Amount"] = clean_numeric_series(grouped_source["Net Amount"])
    grouped_source["VAT Amount"] = clean_numeric_series(grouped_source["VAT Amount"])

    grouped_source["Account"] = grouped_source["Account"].apply(
        lambda value: "Unassigned"
        if pd.isna(value) or str(value).strip() == ""
        else str(value).strip()
    )

    return (
        grouped_source.groupby("Account", as_index=False)
        .agg(
            Count=("Account", "count"),
            **{"Gross Amount": ("Gross Amount", "sum")},
            **{"Net Amount": ("Net Amount", "sum")},
            **{"VAT Amount": ("VAT Amount", "sum")},
        )
        .sort_values("Account")
    )


def prepare_sheet_for_export(df: pd.DataFrame) -> pd.DataFrame:
    """Convert dates to real datetime values so Excel can format them."""
    export_df = df.copy()

    if "Date" in export_df.columns:
        export_df["Date"] = pd.to_datetime(export_df["Date"], errors="coerce")

    return export_df


def format_data_sheet(
    writer: pd.ExcelWriter,
    sheet_name: str,
    df: pd.DataFrame,
    money_columns: list[str],
    date_columns: list[str],
    currency_label: str,
) -> None:
    """Apply bold headers, frozen top row, column widths, and currency formats."""
    workbook = writer.book
    worksheet = writer.sheets[sheet_name]

    header_format = workbook.add_format(
        {
            "bold": True,
            "bg_color": "#4472C4",
            "font_color": "#FFFFFF",
            "border": 1,
            "valign": "vcenter",
        }
    )
    text_format = workbook.add_format({"border": 1, "valign": "vcenter"})
    currency_format = workbook.add_format(
        {
            "num_format": excel_currency_format(currency_label),
            "border": 1,
            "valign": "vcenter",
        }
    )
    date_format = workbook.add_format(
        {"num_format": "dd mmm yyyy", "border": 1, "valign": "vcenter"}
    )
    integer_format = workbook.add_format(
        {"num_format": "#,##0", "border": 1, "valign": "vcenter"}
    )
    rate_format = workbook.add_format(
        {"num_format": "0.0000", "border": 1, "valign": "vcenter"}
    )

    for column_index, column_name in enumerate(df.columns):
        worksheet.write(
            0,
            column_index,
            currency_aware_column_label(column_name, currency_label),
            header_format,
        )

    worksheet.freeze_panes(1, 0)

    for column_index, column_name in enumerate(df.columns):
        column_values = df[column_name].astype(str).tolist()
        column_width = max([len(str(column_name))] + [len(value) for value in column_values])
        column_width = min(max(column_width + 2, 12), 40)

        if column_name in money_columns:
            worksheet.set_column(column_index, column_index, column_width, currency_format)
        elif column_name in date_columns:
            worksheet.set_column(column_index, column_index, column_width, date_format)
        elif column_name in {"Entry No.", "Count"}:
            worksheet.set_column(column_index, column_index, column_width, integer_format)
        elif column_name == "Exchange Rate":
            worksheet.set_column(column_index, column_index, column_width, rate_format)
        else:
            worksheet.set_column(column_index, column_index, column_width, text_format)


def write_summary_sheet(
    workbook,
    transactions: pd.DataFrame,
    client_setup: dict,
) -> None:
    """Build the Summary sheet with engagement details, metrics, and account totals."""
    worksheet = workbook.add_worksheet("Summary")
    currency_label = client_setup.get("currency", "EUR (€)")
    client_company_name = client_setup.get("client_company_name", "")

    title_text = (
        f"{client_company_name.strip()} Bookkeeping Summary"
        if client_company_name.strip()
        else "Bookkeeping Summary"
    )

    title_format = workbook.add_format({"bold": True, "font_size": 16})
    section_format = workbook.add_format({"bold": True, "font_size": 12})
    label_format = workbook.add_format({"bold": True})
    header_format = workbook.add_format(
        {"bold": True, "bg_color": "#D9E1F2", "border": 1, "valign": "vcenter"}
    )
    text_format = workbook.add_format({"border": 1, "valign": "vcenter"})
    currency_format = workbook.add_format(
        {
            "num_format": excel_currency_format(currency_label),
            "border": 1,
            "valign": "vcenter",
        }
    )
    integer_format = workbook.add_format(
        {"num_format": "#,##0", "border": 1, "valign": "vcenter"}
    )

    worksheet.set_column(0, 0, 36)
    worksheet.set_column(1, 5, 16)

    worksheet.write(0, 0, title_text, title_format)

    current_row = 2
    engagement_details = [
        ("Client Type", client_setup.get("client_type", "")),
        ("Jurisdiction", client_setup.get("jurisdiction", "")),
        ("Currency", currency_label),
        ("VAT Registered", client_setup.get("vat_registered", "")),
        ("Recommended VAT Rate", client_setup.get("recommended_vat_rate", "")),
        ("Default VAT Rate", client_setup.get("default_vat_rate", "")),
        ("Accounting Period Start", client_setup.get("period_start", "")),
        ("Accounting Period End", client_setup.get("period_end", "")),
    ]

    for label, value in engagement_details:
        worksheet.write(current_row, 0, label, label_format)
        worksheet.write(current_row, 1, str(value), text_format)
        current_row += 1

    current_row += 1
    metrics = build_summary_metrics(transactions)
    symbol = currency_symbol(currency_label)

    metric_rows = [
        (f"Total Money In ({symbol})", metrics["total_money_in"], currency_format),
        (f"Total Money Out ({symbol})", metrics["total_money_out"], currency_format),
        (f"Net Movement ({symbol})", metrics["net_movement"], currency_format),
        (f"Total Net Amount ({symbol})", metrics["total_net_amount"], currency_format),
        (f"Total VAT Amount ({symbol})", metrics["total_vat_amount"], currency_format),
        ("Number of Transactions", metrics["transaction_count"], integer_format),
        (
            "Number of Unassigned / Suspense transactions",
            metrics["uncategorized_count"],
            integer_format,
        ),
    ]

    for label, value, value_format in metric_rows:
        worksheet.write(current_row, 0, label, label_format)
        worksheet.write(current_row, 1, value, value_format)
        current_row += 1

    current_row += 1
    worksheet.write(current_row, 0, "Transactions by Account", section_format)
    current_row += 1

    account_headers = ["Account", "Count", "Gross Amount", "Net Amount", "VAT Amount"]
    for column_index, header in enumerate(account_headers):
        worksheet.write(
            current_row,
            column_index,
            currency_aware_column_label(header, currency_label),
            header_format,
        )
    current_row += 1

    account_summary = build_account_summary(transactions)
    for _, account_row in account_summary.iterrows():
        worksheet.write(current_row, 0, account_row["Account"], text_format)
        worksheet.write(current_row, 1, account_row["Count"], integer_format)
        worksheet.write(current_row, 2, account_row["Gross Amount"], currency_format)
        worksheet.write(current_row, 3, account_row["Net Amount"], currency_format)
        worksheet.write(current_row, 4, account_row["VAT Amount"], currency_format)
        current_row += 1


def write_trial_balance_sheet(
    writer: pd.ExcelWriter,
    trial_balance: pd.DataFrame,
    validation: dict,
    currency_label: str,
) -> None:
    """Write the Working Trial Balance sheet with totals and balanced status."""
    trial_balance.to_excel(writer, sheet_name="Trial Balance", index=False)

    format_data_sheet(
        writer,
        "Trial Balance",
        trial_balance,
        money_columns=[
            "Current Year Debit",
            "Current Year Credit",
            "Prior Year Debit",
            "Prior Year Credit",
        ],
        date_columns=[],
        currency_label=currency_label,
    )

    workbook = writer.book
    worksheet = writer.sheets["Trial Balance"]

    label_format = workbook.add_format({"bold": True, "border": 1, "valign": "vcenter"})
    currency_format = workbook.add_format(
        {
            "bold": True,
            "num_format": excel_currency_format(currency_label),
            "border": 1,
            "valign": "vcenter",
        }
    )
    status_format = workbook.add_format({"bold": True, "italic": True})

    total_row = len(trial_balance) + 1
    worksheet.write(total_row, 0, "", label_format)
    worksheet.write(total_row, 1, "TOTAL", label_format)
    worksheet.write(total_row, 2, "", label_format)
    worksheet.write(total_row, 3, validation["total_current_year_debit"], currency_format)
    worksheet.write(total_row, 4, validation["total_current_year_credit"], currency_format)
    worksheet.write(total_row, 5, validation["total_prior_year_debit"], currency_format)
    worksheet.write(total_row, 6, validation["total_prior_year_credit"], currency_format)

    status_row = total_row + 2
    status_text = (
        "Trial Balance Balanced"
        if validation["balanced"]
        else "Trial Balance Out of Balance"
    )
    worksheet.write(status_row, 0, "Status", label_format)
    worksheet.write(status_row, 1, status_text, status_format)

    if not validation["balanced"]:
        worksheet.write(
            status_row + 1,
            0,
            "Difference",
            label_format,
        )
        worksheet.write(
            status_row + 1,
            1,
            validation["difference"],
            currency_format,
        )


def export_to_excel(
    transactions: pd.DataFrame,
    journal_entries: pd.DataFrame,
    general_ledger: pd.DataFrame,
    trial_balance: pd.DataFrame,
    trial_balance_validation: dict,
    client_setup: dict,
) -> Path:
    """Save a five-sheet Excel working paper with client currency formatting."""
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = EXPORT_DIR / f"lucky_cookie_export_{timestamp}.xlsx"
    currency_label = client_setup.get("currency", "EUR (€)")

    # Recalculate VAT so the export always matches the latest VAT rates
    transactions = calculate_vat_amounts(transactions)
    transactions_export = prepare_sheet_for_export(
        transactions.reindex(columns=TRANSACTIONS_EXPORT_COLUMNS)
    )
    journal_export = prepare_sheet_for_export(journal_entries)
    general_ledger_export = prepare_sheet_for_export(general_ledger)

    transaction_money_columns = [
        "Money In",
        "Money Out",
        "Amount",
        "Bank Balance",
        "VAT Amount",
        "Net Amount",
    ]

    with pd.ExcelWriter(output_path, engine="xlsxwriter") as writer:
        # Sheet order: Summary, Transactions, Journal Entries, General Ledger, Trial Balance
        write_summary_sheet(writer.book, transactions, client_setup)

        transactions_export.to_excel(writer, sheet_name="Transactions", index=False)
        journal_export.to_excel(writer, sheet_name="Journal Entries", index=False)
        general_ledger_export.to_excel(writer, sheet_name="General Ledger", index=False)

        format_data_sheet(
            writer,
            "Transactions",
            transactions_export,
            money_columns=transaction_money_columns,
            date_columns=["Date"],
            currency_label=currency_label,
        )
        format_data_sheet(
            writer,
            "Journal Entries",
            journal_export,
            money_columns=["Debit", "Credit", "VAT Amount", "Net Amount", "Gross Amount"],
            date_columns=["Date"],
            currency_label=currency_label,
        )
        format_data_sheet(
            writer,
            "General Ledger",
            general_ledger_export,
            money_columns=["Debit", "Credit", "Running Balance"],
            date_columns=["Date"],
            currency_label=currency_label,
        )
        write_trial_balance_sheet(
            writer,
            trial_balance,
            trial_balance_validation,
            currency_label,
        )

    return output_path


def clear_mapped_results() -> None:
    """Clear mapping and reporting results when a new file is uploaded."""
    st.session_state.standardised_transactions = None
    st.session_state.journal_entries = None
    st.session_state.general_ledger = None
    st.session_state.trial_balance = None
    st.session_state.trial_balance_validation = None
    st.session_state.manual_vat_transaction_ids = []
    clear_ai_classification_state(st.session_state)


def clear_ai_classification_state(session: Any) -> None:
    """Clear unconfirmed AI proposals without touching transaction data."""
    session["ai_classification_proposals"] = []
    session["ai_classification_client_id"] = None
    session["ai_classification_generation"] = session.get(
        "ai_classification_generation", 0
    ) + 1


def clear_reporting_results() -> None:
    """Clear General Ledger and Trial Balance when journal entries change."""
    st.session_state.general_ledger = None
    st.session_state.trial_balance = None
    st.session_state.trial_balance_validation = None


def normalize_client_setup_dates(client_setup: dict) -> dict:
    """Convert persisted ISO period dates back to date objects for the UI."""
    setup = dict(client_setup)
    for field in ("period_start", "period_end"):
        value = setup.get(field)
        if isinstance(value, str) and value:
            setup[field] = date.fromisoformat(value)
    return setup


def clear_upload_session_state(session: dict) -> None:
    """Remove raw upload state from the Streamlit session."""
    session.pop("raw_data", None)
    session.pop("uploaded_filename", None)


def clear_derived_reporting_session_state(session: dict) -> None:
    """Remove journal, GL, and TB outputs derived from prior work."""
    session["journal_entries"] = None
    session["general_ledger"] = None
    session["trial_balance"] = None
    session["trial_balance_validation"] = None


def reset_session_for_new_engagement(session: dict) -> None:
    """Clear the current in-session engagement without deleting saved files."""
    session["client_setup"] = {}
    session["standardised_transactions"] = None
    session["manual_vat_transaction_ids"] = []
    session["active_engagement_key"] = None
    session["engagement_overwrite_key"] = None
    session["confirm_new_engagement"] = False
    clear_ai_classification_state(session)
    clear_upload_session_state(session)
    clear_derived_reporting_session_state(session)


def apply_loaded_engagement_to_session(session: dict, loaded: dict) -> None:
    """Replace the active session engagement with a saved snapshot."""
    clear_upload_session_state(session)
    clear_derived_reporting_session_state(session)
    session["client_setup"] = normalize_client_setup_dates(loaded["client_setup"])
    session["standardised_transactions"] = loaded["transactions"]
    session["manual_vat_transaction_ids"] = list(loaded["manual_vat_transaction_ids"])
    session["active_engagement_key"] = loaded["manifest"]["engagement_key"]
    session["engagement_overwrite_key"] = None
    session["confirm_new_engagement"] = False
    clear_ai_classification_state(session)


def build_engagement_display_label(record: dict) -> str:
    """Build a human-readable saved engagement label for the selectbox."""
    company = (record.get("client_company_name") or "").strip()
    client_id = record.get("client_id", "")
    period_start = record.get("period_start", "")
    period_end = record.get("period_end", "")
    saved_at = record.get("saved_at", "")

    parts = []
    if company:
        parts.append(company)
    parts.append(client_id)
    parts.append(f"{period_start} to {period_end}")
    if saved_at:
        parts.append(f"saved {saved_at}")
    return " — ".join(parts)


def current_engagement_key_from_setup(client_setup: dict) -> str:
    """Derive the engagement key from the current Client Setup values."""
    return build_engagement_key(
        client_setup["client_id"],
        client_setup["period_start"],
        client_setup["period_end"],
    )


def engagement_identity_changed(session: dict, client_setup: dict) -> bool:
    """Return True when Client Setup no longer matches the loaded engagement key."""
    active_key = session.get("active_engagement_key")
    if not active_key:
        return False

    try:
        return current_engagement_key_from_setup(client_setup) != active_key
    except ValueError:
        return True


def engagement_snapshot_exists(
    engagement_key: str,
    storage_root: Path | str | None = None,
) -> bool:
    """Return True when a saved engagement snapshot already exists on disk."""
    return (
        resolve_engagement_dir(engagement_key, storage_root) / MANIFEST_FILENAME
    ).exists()


def can_save_engagement(client_setup: dict, transactions: pd.DataFrame | None) -> str | None:
    """Return an error message when the current session cannot be saved."""
    if validate_client_id(client_setup.get("client_id", "")) is not None:
        return "Enter a valid Client ID before saving."

    if transactions is None:
        return "Apply column mapping or load an engagement before saving."

    try:
        current_engagement_key_from_setup(client_setup)
    except ValueError as error:
        return str(error)

    return None


def show_engagement_status_message() -> None:
    """Show a one-time save/load/new engagement status message."""
    message = st.session_state.pop("engagement_status_message", None)
    if not message:
        return

    level, text = message
    if level == "success":
        st.success(text)
    elif level == "error":
        st.error(text)


def render_saved_engagements(client_setup: dict) -> None:
    """Show save, load, and new engagement controls near Client Setup."""
    st.subheader("Saved Engagements")
    st.write(
        "Save current work to reopen later, or load a previously saved engagement. "
        "Journal entries, General Ledger, and Trial Balance are regenerated after loading."
    )

    show_engagement_status_message()

    if st.session_state.get("engagement_overwrite_key"):
        overwrite_key = st.session_state["engagement_overwrite_key"]
        st.warning(
            f"An engagement already exists at `{overwrite_key}`. "
            "Confirm overwrite to replace the saved snapshot."
        )
        confirm_col, cancel_col = st.columns(2)
        with confirm_col:
            if st.button("Confirm Overwrite", key="confirm_overwrite_engagement"):
                save_error = can_save_engagement(
                    client_setup,
                    st.session_state.get("standardised_transactions"),
                )
                if save_error:
                    st.session_state.engagement_status_message = ("error", save_error)
                else:
                    try:
                        engagement_key = save_engagement(
                            client_setup,
                            st.session_state.standardised_transactions,
                            manual_vat_transaction_ids=st.session_state.get(
                                "manual_vat_transaction_ids", []
                            ),
                        )
                        st.session_state.active_engagement_key = engagement_key
                        st.session_state.engagement_overwrite_key = None
                        st.session_state.engagement_status_message = (
                            "success",
                            f"Saved engagement `{engagement_key}`.",
                        )
                    except (ValueError, OSError) as error:
                        st.session_state.engagement_status_message = (
                            "error",
                            f"Could not save engagement: {error}",
                        )
                st.rerun()
        with cancel_col:
            if st.button("Cancel Save", key="cancel_overwrite_engagement"):
                st.session_state.engagement_overwrite_key = None
                st.rerun()
        return

    if st.session_state.get("confirm_new_engagement"):
        st.warning(
            "Starting a new engagement will clear the current session work. "
            "Saved engagement files on disk are not deleted."
        )
        confirm_col, cancel_col = st.columns(2)
        with confirm_col:
            if st.button("Confirm New Engagement", key="confirm_new_engagement"):
                reset_session_for_new_engagement(st.session_state)
                st.session_state.engagement_status_message = (
                    "success",
                    "Started a new engagement.",
                )
                st.rerun()
        with cancel_col:
            if st.button("Cancel New Engagement", key="cancel_new_engagement"):
                st.session_state.confirm_new_engagement = False
                st.rerun()
        return

    try:
        saved_records = list_engagements()
    except OSError as error:
        st.error(f"Could not list saved engagements: {error}")
        saved_records = []

    label_by_key = {
        record["engagement_key"]: build_engagement_display_label(record)
        for record in saved_records
    }
    engagement_keys = [record["engagement_key"] for record in saved_records]

    save_error = can_save_engagement(
        client_setup,
        st.session_state.get("standardised_transactions"),
    )

    load_col, new_col, save_col = st.columns(3)

    with load_col:
        selected_key = st.selectbox(
            "Saved engagement",
            options=[""] + engagement_keys,
            format_func=lambda key: label_by_key.get(key, "Select a saved engagement")
            if key
            else "Select a saved engagement",
        )
        if st.button("Load Engagement", key="load_engagement"):
            if not selected_key:
                st.error("Select a saved engagement to load.")
            else:
                try:
                    loaded = load_engagement(selected_key)
                    apply_loaded_engagement_to_session(st.session_state, loaded)
                    st.session_state.engagement_status_message = (
                        "success",
                        f"Loaded engagement `{selected_key}`.",
                    )
                    st.rerun()
                except (ValueError, OSError, FileNotFoundError) as error:
                    st.error(f"Could not load engagement: {error}")

    with new_col:
        if st.button("New Engagement", key="new_engagement"):
            if st.session_state.get("standardised_transactions") is not None:
                st.session_state.confirm_new_engagement = True
                st.rerun()
            else:
                reset_session_for_new_engagement(st.session_state)
                st.session_state.engagement_status_message = (
                    "success",
                    "Started a new engagement.",
                )
                st.rerun()

    with save_col:
        if st.button(
            "Save Engagement",
            key="save_engagement",
            disabled=save_error is not None,
        ):
            try:
                engagement_key = current_engagement_key_from_setup(client_setup)
            except ValueError as error:
                st.error(str(error))
            else:
                if engagement_snapshot_exists(engagement_key):
                    st.session_state.engagement_overwrite_key = engagement_key
                    st.rerun()
                else:
                    try:
                        saved_key = save_engagement(
                            client_setup,
                            st.session_state.standardised_transactions,
                            manual_vat_transaction_ids=st.session_state.get(
                                "manual_vat_transaction_ids", []
                            ),
                        )
                        st.session_state.active_engagement_key = saved_key
                        st.session_state.engagement_status_message = (
                            "success",
                            f"Saved engagement `{saved_key}`.",
                        )
                        st.rerun()
                    except (ValueError, OSError) as error:
                        st.error(f"Could not save engagement: {error}")

    if save_error:
        st.caption(save_error)

    active_key = st.session_state.get("active_engagement_key")
    if active_key:
        st.caption(f"Active engagement key: `{active_key}`")


def show_engagement_identity_warning(client_setup: dict) -> None:
    """Warn when Client Setup no longer matches the loaded engagement identity."""
    if engagement_identity_changed(st.session_state, client_setup):
        st.warning(
            "Client ID or accounting period has changed since this engagement was loaded "
            "or last saved. Saving will create or target a different engagement."
        )


def configured_openai_api_key() -> str | None:
    """Return an API key from the environment or ignored Streamlit secrets."""
    environment_key = os.getenv("OPENAI_API_KEY")
    if environment_key:
        return environment_key
    try:
        secret_key = st.secrets.get("OPENAI_API_KEY")
    except Exception:
        return None
    return str(secret_key) if secret_key else None


def selected_development_simulation() -> str | None:
    """Return an opt-in service-boundary fault only in development mode."""
    if os.getenv("LUCKY_COOKIE_DEV_MODE", "").lower() != "true":
        return None
    with st.expander("Development-only AI failure simulation"):
        simulation = st.selectbox(
            "Simulate AI failure",
            options=[
                "None (disabled)",
                "Missing API key",
                "Timeout",
                "Malformed structured output",
                "Unsupported account recommendation",
            ],
            key="ai_development_failure_simulation",
            help="This is local-only and does not expose API keys or alter bookkeeping data.",
        )
    return {
        "Missing API key": "missing_api_key",
        "Timeout": "timeout",
        "Malformed structured output": "malformed_structured_output",
        "Unsupported account recommendation": "unsupported_wtb_code",
    }.get(simulation)


def record_ai_run(
    event: TelemetryRun,
    *,
    ai_validated_count: int,
    ai_failed_validation_count: int,
    ai_omitted_count: int,
    api_call_count: int,
    input_tokens: int | None,
    output_tokens: int | None,
    api_status: str,
    fallback_reason: FallbackReason | None,
) -> None:
    """Persist telemetry without allowing a local logging fault to break review."""
    try:
        finish_ai_run(
            event,
            ai_validated_count=ai_validated_count,
            ai_failed_validation_count=ai_failed_validation_count,
            ai_omitted_count=ai_omitted_count,
            api_call_count=api_call_count,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            api_status=api_status,
            fallback_reason=fallback_reason,
        )
    except Exception:
        # The classification result remains safe even when optional local telemetry fails.
        pass


def show_unresolved_work_warning(
    transactions: pd.DataFrame,
    *,
    before_action: str,
) -> int:
    """Warn that unresolved work is neither complete nor audit-ready."""
    unresolved_count = int(
        transactions["Account"].apply(is_unassigned_account).sum()
    )
    if unresolved_count:
        st.warning(
            f"{unresolved_count} unresolved or Suspense transaction(s) remain. "
            "This engagement is not complete or audit-ready. Review these rows "
            f"before {before_action}."
        )
    return unresolved_count


def render_ai_classification_review(
    transactions: pd.DataFrame,
    client_setup: dict,
    vat_options: list[str],
) -> pd.DataFrame:
    """Render unresolved-only AI proposals and apply human-confirmed choices."""
    st.subheader("AI Classification Proposals")
    unresolved = select_unresolved_transactions(transactions)
    if unresolved.empty:
        clear_ai_classification_state(st.session_state)
        st.info("No unresolved transactions are eligible for AI classification.")
        return transactions

    st.caption(
        "AI processes unresolved rows only. Suggestions do not change transactions "
        "until you confirm them, and VAT amounts remain deterministically calculated."
    )
    batch = unresolved.head(AI_CLASSIFICATION_BATCH_SIZE)
    if len(unresolved) > len(batch):
        st.caption(
            f"The next {len(batch)} of {len(unresolved)} unresolved transactions "
            "will be classified in this batch."
        )

    development_simulation = selected_development_simulation()

    if st.button("Classify unresolved with AI", key="classify_unresolved_with_ai"):
        try:
            telemetry_event = start_ai_run(
                transactions,
                client_id=str(client_setup.get("client_id", "unknown")),
                engagement_key=st.session_state.get("active_engagement_key"),
                unresolved_before_ai_count=len(unresolved),
                ai_requested_count=len(batch),
                model_name=configured_model_name(DEFAULT_OPENAI_MODEL),
            )
            with st.spinner("Preparing classification proposals..."):
                result = run_unresolved_classification(
                    batch,
                    client_setup=client_setup,
                    wtb_master=WTB_MASTER,
                    transaction_types=TRANSACTION_TYPES,
                    vat_options=vat_options,
                    api_key=configured_openai_api_key(),
                    development_simulation=development_simulation,
                )
        except OpenAIClassificationError as error:
            record_ai_run(
                telemetry_event,
                ai_validated_count=0,
                ai_failed_validation_count=error.failed_validation_count,
                ai_omitted_count=error.omitted_count,
                api_call_count=error.api_call_count,
                input_tokens=error.input_tokens,
                output_tokens=error.output_tokens,
                api_status=error.api_status,
                fallback_reason=cast(FallbackReason, error.reason),
            )
            st.warning(
                "AI classification is currently unavailable. Your transactions have not "
                "been changed and remain ready for manual review."
            )
        except Exception:
            st.warning(
                "AI classification is currently unavailable. Your transactions have not "
                "been changed and remain ready for manual review."
            )
        else:
            proposals = result.proposals
            record_ai_run(
                telemetry_event,
                ai_validated_count=len(proposals),
                ai_failed_validation_count=0,
                ai_omitted_count=0,
                api_call_count=1,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                api_status="completed",
                fallback_reason=None,
            )
            st.session_state.ai_classification_proposals = [
                proposal.to_dict() for proposal in proposals
            ]
            st.session_state.ai_classification_client_id = client_setup.get("client_id")
            st.session_state.ai_classification_generation = st.session_state.get(
                "ai_classification_generation", 0
            ) + 1
            st.rerun()

    if (
        st.session_state.get("ai_classification_client_id")
        not in {None, client_setup.get("client_id")}
    ):
        clear_ai_classification_state(st.session_state)
        st.warning("Client details changed, so prior AI proposals were discarded.")
        return transactions

    stored = st.session_state.get("ai_classification_proposals", [])
    if not stored:
        return transactions

    proposals = [ClassificationProposal(**values) for values in stored]
    proposal_by_id = {proposal.transaction_id: proposal for proposal in proposals}
    account_name_by_code = dict(zip(WTB_MASTER["Code"], WTB_MASTER["Account Name"]))
    current_by_id = {
        str(row.get("Transaction ID")): row for _, row in transactions.iterrows()
    }
    review_rows = []
    for proposal in proposals:
        current = current_by_id.get(proposal.transaction_id)
        if current is None:
            clear_ai_classification_state(st.session_state)
            st.warning("Transactions changed, so prior AI proposals were discarded.")
            return transactions
        if not proposal_matches_snapshot(
            proposal,
            current,
            client_setup=client_setup,
            transaction_types=TRANSACTION_TYPES,
            vat_options=vat_options,
            wtb_master=WTB_MASTER,
        ):
            clear_ai_classification_state(st.session_state)
            st.warning("Transactions changed, so prior AI proposals were discarded.")
            return transactions
        review_rows.append(
            {
                "Confirm": False,
                "Remember for client": False,
                "Overwrite mapping": False,
                "Transaction ID": proposal.transaction_id,
                "Description": current.get("Description", ""),
                "AI Status": proposal.status,
                "Account": account_name_by_code.get(
                    proposal.suggested_wtb_code, ""
                ),
                "Transaction Type": proposal.suggested_transaction_type or "",
                "VAT Rate": proposal.suggested_vat_rate or "",
                "Confidence": proposal.confidence,
                "Reason": proposal.reason,
            }
        )

    review_frame = pd.DataFrame(review_rows)
    editable_columns = {
        "Confirm",
        "Remember for client",
        "Overwrite mapping",
        "Account",
        "Transaction Type",
        "VAT Rate",
    }
    reviewed = st.data_editor(
        review_frame,
        key=(
            "ai_classification_review_"
            f"{st.session_state.get('ai_classification_generation', 0)}"
        ),
        num_rows="fixed",
        use_container_width=True,
        disabled=[
            column for column in review_frame.columns if column not in editable_columns
        ],
        column_config={
            "Confirm": st.column_config.CheckboxColumn("Confirm"),
            "Remember for client": st.column_config.CheckboxColumn(
                "Remember for client"
            ),
            "Overwrite mapping": st.column_config.CheckboxColumn(
                "Overwrite mapping",
                help="Explicitly replace a conflicting client mapping.",
            ),
            "Account": st.column_config.SelectboxColumn(
                "Account", options=ACCOUNT_OPTIONS, required=False
            ),
            "Transaction Type": st.column_config.SelectboxColumn(
                "Transaction Type", options=TRANSACTION_TYPE_OPTIONS, required=False
            ),
            "VAT Rate": st.column_config.SelectboxColumn(
                "VAT Rate", options=[""] + vat_options, required=False
            ),
        },
    )

    if st.button("Apply confirmed AI proposals", key="apply_confirmed_ai_proposals"):
        if any(
            proposal.transaction_id not in current_by_id
            or not proposal_matches_snapshot(
                proposal,
                current_by_id[proposal.transaction_id],
                client_setup=client_setup,
                transaction_types=TRANSACTION_TYPES,
                vat_options=vat_options,
                wtb_master=WTB_MASTER,
            )
            for proposal in proposals
        ):
            clear_ai_classification_state(st.session_state)
            st.warning("Transactions changed, so prior AI proposals were discarded.")
            return transactions
        updated = transactions.copy()
        manual_vat_ids = set(st.session_state.get("manual_vat_transaction_ids", []))
        applied_count = 0
        errors = []

        for _, reviewed_row in reviewed.iterrows():
            if not bool(reviewed_row["Confirm"]):
                continue
            transaction_id = str(reviewed_row["Transaction ID"])
            proposal = proposal_by_id[transaction_id]
            account_name = str(reviewed_row["Account"] or "").strip()
            wtb_code = WTB_CODE_BY_ACCOUNT.get(account_name, "")
            remember = bool(reviewed_row["Remember for client"])
            rule_applied = RULE_APPLIED_CLIENT_MAPPING if remember else AI_CONFIRMED_RULE

            try:
                candidate = apply_confirmed_classification(
                    updated,
                    proposal,
                    final_wtb_code=wtb_code,
                    final_transaction_type=str(
                        reviewed_row["Transaction Type"] or ""
                    ).strip(),
                    final_vat_rate=str(reviewed_row["VAT Rate"] or "").strip(),
                    wtb_master=WTB_MASTER,
                    client_setup=client_setup,
                    transaction_types=set(TRANSACTION_TYPES),
                    vat_options=set(vat_options),
                    rule_applied=rule_applied,
                )
                if remember:
                    transaction_row = candidate.loc[
                        candidate["Transaction ID"].astype(str) == transaction_id
                    ].iloc[0]
                    runtime_mapping_path = ensure_runtime_mapping_library(
                        wtb_master=WTB_MASTER
                    )
                    remember_client_mapping(
                        client_setup["client_id"],
                        str(transaction_row["Description"]),
                        wtb_code,
                        path=runtime_mapping_path,
                        wtb_master=WTB_MASTER,
                        overwrite=bool(reviewed_row["Overwrite mapping"]),
                    )
            except (ValueError, OSError, MappingConflictError) as error:
                errors.append(f"{transaction_id}: {error}")
                continue

            updated = candidate
            matching_index = updated.index[
                updated["Transaction ID"].astype(str) == transaction_id
            ][0]
            updated.at[matching_index, "Notes"] = append_note(
                updated.at[matching_index, "Notes"],
                "AI proposal confirmed by human.",
            )
            manual_vat_ids.add(transaction_id)
            applied_count += 1

        for error_message in errors:
            st.error(error_message)
        if applied_count:
            updated = calculate_vat_amounts(updated)
            st.session_state.standardised_transactions = updated
            st.session_state.manual_vat_transaction_ids = list(manual_vat_ids)
            st.session_state.journal_entries = None
            clear_reporting_results()
            clear_ai_classification_state(st.session_state)
            st.success(f"Applied {applied_count} human-confirmed classification(s).")
            st.rerun()

    return transactions


def render_review_and_reporting(client_setup: dict) -> None:
    """Show review, journal generation, reporting, and export for current transactions."""
    st.subheader("Step 3 — Review & Categorise Transactions")
    st.write(
        "Edit transaction type, account, VAT rate, and notes in the table below. "
        "Blank transaction type and account are auto-suggested from Description and Vendor. "
        "VAT Rate is suggested from account and transaction type. "
        "VAT Amount and Net Amount are calculated automatically."
    )

    transaction_vat_rates = get_vat_rate_options(
        client_setup["jurisdiction"],
        client_setup["vat_registered"],
    )
    transaction_vat_rate_options = (
        transaction_vat_rates
        if "" in transaction_vat_rates
        else [""] + transaction_vat_rates
    )

    editor_disabled_columns = [
        column
        for column in EDITOR_VISIBLE_COLUMNS
        if column not in EDITABLE_TRANSACTION_COLUMNS
    ]

    # Suggest transaction type, account, and VAT rate before showing the editor
    transactions_for_editor = apply_transaction_suggestions(
        st.session_state.standardised_transactions.copy()
    )
    transactions_for_editor = apply_vat_rate_suggestions(
        transactions_for_editor,
        client_setup,
    )
    editor_data = prepare_transactions_for_editor(
        transactions_for_editor,
        vat_rate_options=transaction_vat_rate_options,
    )
    currency_label = client_setup.get("currency", "EUR (€)")
    editor_column_config = monetary_column_config(editor_data.columns, currency_label)
    editor_column_config.update(
        {
            "Vendor / Customer": st.column_config.TextColumn("Vendor / Customer"),
            "Invoice Number": st.column_config.TextColumn("Invoice Number"),
            "Reference": st.column_config.TextColumn("Reference"),
            "Transaction Type": st.column_config.SelectboxColumn(
                "Transaction Type",
                options=TRANSACTION_TYPE_OPTIONS,
                required=False,
            ),
            "Account": st.column_config.SelectboxColumn(
                "Account",
                options=ACCOUNT_OPTIONS,
                required=False,
            ),
            "VAT Rate": st.column_config.SelectboxColumn(
                "VAT Rate",
                options=transaction_vat_rate_options,
                required=False,
            ),
            "Review Status": st.column_config.SelectboxColumn(
                "Review Status",
                options=REVIEW_STATUSES,
                required=False,
            ),
            "Rule Applied": st.column_config.TextColumn("Rule Applied"),
            "Notes": st.column_config.TextColumn("Notes"),
        }
    )

    edited_visible = st.data_editor(
        editor_data,
        num_rows="fixed",
        use_container_width=True,
        disabled=editor_disabled_columns,
        column_config=editor_column_config,
    )

    edited_transactions = apply_edited_transactions(
        transactions_for_editor,
        edited_visible,
    )

    # Remember manual VAT Rate changes before re-applying suggestions
    track_manual_vat_edits(transactions_for_editor, edited_transactions)

    # Suggest transaction type and account only where the user has not chosen values yet
    edited_transactions = apply_transaction_suggestions(edited_transactions)
    edited_transactions = apply_vat_rate_suggestions(
        edited_transactions,
        client_setup,
    )

    # Recalculate VAT amounts from the current VAT Rate on each row
    transactions_with_vat = calculate_vat_amounts(edited_transactions)

    # Keep posting accounts on transactions after journal entries have been generated
    if st.session_state.get("journal_entries") is not None:
        transactions_with_vat = apply_posting_accounts(transactions_with_vat)

    st.session_state.standardised_transactions = transactions_with_vat

    transactions_with_vat = render_ai_classification_review(
        transactions_with_vat,
        client_setup,
        transaction_vat_rates,
    )

    show_transaction_metrics(transactions_with_vat, client_setup)

    show_unresolved_work_warning(
        transactions_with_vat,
        before_action="generating journals",
    )
    if st.button("Generate Journal Entries"):
        updated_transactions, journal_entries = generate_journal_entries(
            transactions_with_vat
        )
        st.session_state.standardised_transactions = updated_transactions
        st.session_state.journal_entries = journal_entries
        clear_reporting_results()
        st.success(
            f"Generated {journal_entries['Entry No.'].nunique()} journal entries "
            f"({len(journal_entries)} lines)."
        )

    if st.session_state.get("journal_entries") is not None:
        st.subheader("Journal Entries")
        st.dataframe(
            st.session_state.journal_entries,
            use_container_width=True,
            hide_index=True,
            column_config=monetary_column_config(
                st.session_state.journal_entries.columns,
                currency_label,
            ),
        )

        if st.button("Generate General Ledger"):
            st.session_state.general_ledger = generate_general_ledger(
                st.session_state.journal_entries
            )
            st.session_state.trial_balance = None
            st.session_state.trial_balance_validation = None
            st.success(
                f"Generated General Ledger with "
                f"{len(st.session_state.general_ledger)} lines."
            )

    if st.session_state.get("general_ledger") is not None:
        st.subheader("General Ledger")
        st.dataframe(
            st.session_state.general_ledger,
            use_container_width=True,
            hide_index=True,
            column_config=monetary_column_config(
                st.session_state.general_ledger.columns,
                currency_label,
            ),
        )

        if st.button("Generate Trial Balance"):
            try:
                st.session_state.trial_balance = generate_trial_balance(
                    st.session_state.general_ledger
                )
            except ValueError as error:
                st.session_state.trial_balance = None
                st.session_state.trial_balance_validation = None
                st.error(f"Trial Balance generation stopped: {error}")
            else:
                st.session_state.trial_balance_validation = validate_trial_balance(
                    st.session_state.trial_balance
                )
                st.success(
                    f"Generated Trial Balance with "
                    f"{len(st.session_state.trial_balance)} accounts."
                )

    if st.session_state.get("trial_balance") is not None:
        st.subheader("Trial Balance")
        st.dataframe(
            st.session_state.trial_balance,
            use_container_width=True,
            hide_index=True,
            column_config=monetary_column_config(
                st.session_state.trial_balance.columns,
                currency_label,
            ),
        )

        show_trial_balance_validation(
            st.session_state.trial_balance_validation,
            client_setup,
        )

        st.subheader("Export Working Paper")
        st.write(
            f"Export for **{client_setup.get('client_company_name') or 'Client'}** "
            f"({client_setup.get('currency', '')})."
        )

        show_unresolved_work_warning(
            st.session_state.standardised_transactions,
            before_action="exporting working papers",
        )
        if st.button("Export Excel"):
            try:
                transactions_for_export = calculate_vat_amounts(
                    st.session_state.standardised_transactions
                )
                st.session_state.standardised_transactions = transactions_for_export

                output_path = export_to_excel(
                    transactions_for_export,
                    st.session_state.journal_entries,
                    st.session_state.general_ledger,
                    st.session_state.trial_balance,
                    st.session_state.trial_balance_validation,
                    client_setup=client_setup,
                )
                st.success(f"Exported to `{output_path}`")
            except Exception as error:
                st.error(f"Export failed: {error}")


def render_client_setup() -> dict:
    """Show Step 0 and return the current client engagement settings."""
    st.subheader("Step 0 — Client Setup")
    st.write(
        "Define the client engagement before uploading transactions. "
        "These settings drive currency, VAT options, and the export summary."
    )

    saved_setup = normalize_client_setup_dates(st.session_state.client_setup or {})

    # -----------------------------------------------------------------------
    # A. Client Information
    # -----------------------------------------------------------------------
    st.subheader("A. Client Information")

    client_info_left, client_info_right = st.columns(2)

    with client_info_left:
        raw_client_id = st.text_input(
            "Client ID (required)",
            value=saved_setup.get("client_id", ""),
            placeholder="e.g. acme_ltd",
            help=(
                "Stable identifier for this client. Lowercase letters, numbers, "
                "underscores, and hyphens only. Spaces become underscores."
            ),
        )
        client_id = normalize_client_id(raw_client_id)
        client_id_error = validate_client_id(client_id)

        if client_id_error:
            st.error(client_id_error)
        elif client_id != raw_client_id:
            st.caption(f"Client ID will be saved as: `{client_id}`")

        client_company_name = st.text_input(
            "Client Company Name",
            value=saved_setup.get("client_company_name", ""),
            placeholder="e.g. Acme Ltd",
        )

        saved_client_type = saved_setup.get("client_type", CLIENT_TYPES[0])
        if saved_client_type not in CLIENT_TYPES:
            saved_client_type = CLIENT_TYPES[0]

        client_type = st.selectbox(
            "Client Type",
            options=CLIENT_TYPES,
            index=CLIENT_TYPES.index(saved_client_type),
            help="Lucky Cookie will recommend a default VAT rate based on this choice.",
        )

    with client_info_right:
        jurisdiction = st.selectbox(
            "Jurisdiction",
            options=JURISDICTIONS,
            index=JURISDICTIONS.index(saved_setup.get("jurisdiction", "Ireland"))
            if saved_setup.get("jurisdiction") in JURISDICTIONS
            else 0,
        )

    # Client Type guidance — informational only
    st.info(CLIENT_TYPE_GUIDANCE[client_type])

    if client_type in CLIENT_TYPE_ALERTS:
        st.warning(CLIENT_TYPE_ALERTS[client_type])

    recommended_vat_rate = recommend_default_vat_rate(client_type, jurisdiction)

    # -----------------------------------------------------------------------
    # B. Tax & Currency
    # -----------------------------------------------------------------------
    st.subheader("B. Tax & Currency")

    tax_left, tax_right = st.columns(2)

    suggested_currency = JURISDICTION_CURRENCIES[jurisdiction]
    previous_jurisdiction = saved_setup.get("jurisdiction")
    previous_client_type = saved_setup.get("client_type")

    # Auto-select currency when jurisdiction changes; otherwise keep the saved choice
    if previous_jurisdiction != jurisdiction:
        selected_currency = suggested_currency
    else:
        selected_currency = saved_setup.get("currency", suggested_currency)

    # Re-recommend VAT when client type or jurisdiction changes, or when VAT is turned on
    vat_recommendation_changed = (
        client_type != previous_client_type
        or jurisdiction != previous_jurisdiction
        or saved_setup.get("vat_registered") == "No"
    )

    with tax_left:
        currency = st.selectbox(
            "Currency",
            options=CURRENCY_OPTIONS,
            index=CURRENCY_OPTIONS.index(selected_currency)
            if selected_currency in CURRENCY_OPTIONS
            else CURRENCY_OPTIONS.index(suggested_currency),
            help="Auto-selected from jurisdiction, but you can override if needed.",
        )

    with tax_right:
        vat_registered = st.radio(
            "VAT Registered?",
            options=["Yes", "No"],
            index=0 if saved_setup.get("vat_registered", "Yes") == "Yes" else 1,
            horizontal=True,
        )

        vat_rate_options = get_vat_rate_options(jurisdiction, vat_registered)

        if vat_registered == "No":
            default_vat_rate = NO_VAT
            st.selectbox(
                "Default VAT Rate",
                options=[NO_VAT],
                index=0,
                disabled=True,
            )
        else:
            if vat_recommendation_changed:
                selected_vat_rate = recommended_vat_rate
            else:
                selected_vat_rate = saved_setup.get("default_vat_rate", recommended_vat_rate)

            if selected_vat_rate not in vat_rate_options:
                selected_vat_rate = recommended_vat_rate

            default_vat_rate = st.selectbox(
                "Default VAT Rate",
                options=vat_rate_options,
                index=vat_rate_options.index(selected_vat_rate),
                help="You can override the recommended rate if needed.",
            )
            st.caption(
                "Recommended based on client type and jurisdiction. "
                "Please review before posting."
            )

    # -----------------------------------------------------------------------
    # C. Accounting Period
    # -----------------------------------------------------------------------
    st.subheader("C. Accounting Period")

    period_left, period_right = st.columns(2)

    with period_left:
        period_start = st.date_input(
            "Accounting Period Start Date",
            value=saved_setup.get("period_start", date.today().replace(month=1, day=1)),
        )

    with period_right:
        period_end = st.date_input(
            "Accounting Period End Date",
            value=saved_setup.get("period_end", date.today()),
        )

    client_setup = {
        "client_id": client_id,
        "client_company_name": client_company_name,
        "client_type": client_type,
        "jurisdiction": jurisdiction,
        "currency": currency,
        "vat_registered": vat_registered,
        "recommended_vat_rate": recommended_vat_rate,
        "default_vat_rate": default_vat_rate,
        "period_start": period_start,
        "period_end": period_end,
    }

    st.session_state.client_setup = client_setup
    return client_setup


def show_transaction_metrics(transactions: pd.DataFrame, client_setup: dict) -> None:
    """Display headline totals in Streamlit using the client currency symbol."""
    metrics = build_summary_metrics(transactions)
    currency_label = client_setup.get("currency", "EUR (€)")

    metric_col_1, metric_col_2, metric_col_3, metric_col_4 = st.columns(4)
    metric_col_1.metric("Total Money In", format_money(metrics["total_money_in"], currency_label))
    metric_col_2.metric("Total Money Out", format_money(metrics["total_money_out"], currency_label))
    metric_col_3.metric("Total Net Amount", format_money(metrics["total_net_amount"], currency_label))
    metric_col_4.metric("Total VAT Amount", format_money(metrics["total_vat_amount"], currency_label))

    metric_col_5, metric_col_6, metric_col_7 = st.columns(3)
    metric_col_5.metric("Net Movement", format_money(metrics["net_movement"], currency_label))
    metric_col_6.metric("Transactions", metrics["transaction_count"])
    metric_col_7.metric(
        "Unassigned / Suspense",
        metrics["uncategorized_count"],
    )


# ---------------------------------------------------------------------------
# Streamlit page setup
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="Lucky Cookie Bookkeeper",
    page_icon="🍪",
    layout="wide",
)

if "client_setup" not in st.session_state:
    st.session_state.client_setup = {}
if "active_engagement_key" not in st.session_state:
    st.session_state.active_engagement_key = None
if "engagement_overwrite_key" not in st.session_state:
    st.session_state.engagement_overwrite_key = None
if "confirm_new_engagement" not in st.session_state:
    st.session_state.confirm_new_engagement = False
if "manual_vat_transaction_ids" not in st.session_state:
    st.session_state.manual_vat_transaction_ids = []
if "ai_classification_proposals" not in st.session_state:
    st.session_state.ai_classification_proposals = []
if "ai_classification_client_id" not in st.session_state:
    st.session_state.ai_classification_client_id = None
if "ai_classification_generation" not in st.session_state:
    st.session_state.ai_classification_generation = 0

st.title("🍪 Lucky Cookie Bookkeeper")
st.caption(
    "Personal AI Finance Operating System for bookkeeping and Upwork accounting work."
)

client_setup = render_client_setup()
render_saved_engagements(client_setup)
show_engagement_identity_warning(client_setup)

st.divider()

# A valid Client ID is required before any downstream workflow
if validate_client_id(client_setup.get("client_id", "")) is not None:
    st.error("Enter a valid Client ID in Client Setup to continue.")
    st.stop()

# ---------------------------------------------------------------------------
# File upload
# ---------------------------------------------------------------------------

uploaded_file = st.file_uploader(
    "Upload bank transactions (CSV or Excel)",
    type=["csv", "xlsx", "xls"],
)

if uploaded_file is not None:
    if st.session_state.get("uploaded_filename") != uploaded_file.name:
        try:
            st.session_state.uploaded_filename = uploaded_file.name
            st.session_state.raw_data = load_uploaded_file(uploaded_file)
            clear_mapped_results()
        except Exception as error:
            st.error(f"Could not read the file: {error}")
            st.stop()

    raw_data = st.session_state.raw_data
    source_columns = list(raw_data.columns)

    st.subheader("Uploaded Data")
    st.write("This is the raw file before any column mapping.")
    st.dataframe(raw_data, use_container_width=True, hide_index=True)

    st.subheader("Step 2 — Map Columns")
    st.write(
        "Map the uploaded columns to Lucky Cookie's standard transaction layout. "
        "Required fields are detected automatically where possible."
    )

    column_choices = column_dropdown_options(source_columns)
    detected_amount_mapping = detect_amount_mapping(source_columns)

    mapping_col_left, mapping_col_right = st.columns(2)

    with mapping_col_left:
        st.markdown("**Required mapping**")

        date_column = st.selectbox(
            "Date column",
            options=column_choices,
            index=column_select_index(source_columns, guess_column(source_columns, COLUMN_HINTS["date"])),
        )

        description_column = st.selectbox(
            "Description column",
            options=column_choices,
            index=column_select_index(
                source_columns,
                guess_column(source_columns, COLUMN_HINTS["description"]),
            ),
        )

        amount_mode = st.radio(
            "How are amounts stored in this file?",
            options=[AMOUNT_MODE_SINGLE, AMOUNT_MODE_SPLIT],
            index=0 if detected_amount_mapping["amount_mode"] == AMOUNT_MODE_SINGLE else 1,
            horizontal=True,
        )

        amount_column = NONE_COLUMN
        money_in_column = NONE_COLUMN
        money_out_column = NONE_COLUMN

        if amount_mode == AMOUNT_MODE_SINGLE:
            amount_column = st.selectbox(
                "Amount column",
                options=column_choices,
                index=column_select_index(
                    source_columns,
                    detected_amount_mapping["amount_column"],
                ),
            )
        else:
            money_in_column = st.selectbox(
                "Money In column",
                options=column_choices,
                index=column_select_index(
                    source_columns,
                    detected_amount_mapping["money_in_column"],
                ),
            )

            money_out_column = st.selectbox(
                "Money Out column",
                options=column_choices,
                index=column_select_index(
                    source_columns,
                    detected_amount_mapping["money_out_column"],
                ),
            )

    with mapping_col_right:
        st.markdown("**Optional mapping**")

        reference_column = st.selectbox(
            "Reference column",
            options=column_choices,
            index=column_select_index(
                source_columns,
                guess_column(source_columns, COLUMN_HINTS["reference"]),
            ),
        )

        vendor_column = st.selectbox(
            "Vendor / Customer column",
            options=column_choices,
            index=column_select_index(
                source_columns,
                guess_column(source_columns, COLUMN_HINTS["vendor"]),
            ),
        )

        invoice_column = st.selectbox(
            "Invoice Number column",
            options=column_choices,
            index=column_select_index(
                source_columns,
                guess_column(source_columns, COLUMN_HINTS["invoice"]),
            ),
        )

        balance_column = st.selectbox(
            "Balance column",
            options=column_choices,
            index=column_select_index(
                source_columns,
                guess_column(source_columns, COLUMN_HINTS["balance"]),
            ),
        )

    missing_required_fields = validate_column_mapping(
        date_column=date_column,
        description_column=description_column,
        amount_mode=amount_mode,
        amount_column=amount_column,
        money_in_column=money_in_column,
        money_out_column=money_out_column,
    )

    st.subheader("Import Mapping Summary")
    st.text(
        build_mapping_summary(
            date_column=date_column,
            description_column=description_column,
            reference_column=reference_column,
            vendor_column=vendor_column,
            invoice_column=invoice_column,
            amount_mode=amount_mode,
            amount_column=amount_column,
            money_in_column=money_in_column,
            money_out_column=money_out_column,
            balance_column=balance_column,
        )
    )

    if missing_required_fields:
        st.error(
            "Missing required mapping: "
            + ", ".join(missing_required_fields)
        )
    else:
        st.success("Ready to apply mapping")

    if st.button(
        "Apply Column Mapping",
        type="primary",
        disabled=bool(missing_required_fields),
    ):
        # Mapping Library errors must stop the workflow, never be ignored
        try:
            mapping_library_path = ensure_runtime_mapping_library(
                wtb_master=WTB_MASTER
            )
            global_mapping, client_mapping = load_mapping_library(
                mapping_library_path,
                wtb_master=WTB_MASTER,
            )
        except (ValueError, OSError) as error:
            st.error(f"Mapping Library error: {error}")
            st.stop()

        # Detect non-blank amount values that cannot be parsed — these must
        # never silently become normal zero transactions
        if amount_mode == AMOUNT_MODE_SINGLE:
            amount_column_by_field = {"Amount": amount_column}
        else:
            amount_column_by_field = {
                "Money In": money_in_column,
                "Money Out": money_out_column,
            }
        amount_issues = detect_unparseable_amounts(raw_data, amount_column_by_field)

        if amount_issues:
            issue_lines = [
                f"- {issue['field']} (upload column '{issue['column']}'), "
                f"file row {issue['file_row']}: '{issue['value']}'"
                for issue in amount_issues
            ]
            st.error(
                f"Found {len(amount_issues)} amount value(s) that could not be parsed. "
                "These rows are imported with amount 0.00, marked 'Needs Review', and "
                "will not create journal entries until corrected at the source:\n\n"
                + "\n".join(issue_lines)
            )

        mapped_transactions = build_standardised_dataframe(
            raw_data=raw_data,
            date_column=date_column,
            description_column=description_column,
            reference_column=reference_column,
            vendor_column=vendor_column,
            invoice_column=invoice_column,
            balance_column=balance_column,
            amount_mode=amount_mode,
            amount_column=amount_column,
            money_in_column=money_in_column,
            money_out_column=money_out_column,
            client_setup=client_setup,
        )
        mapped_transactions = flag_unparseable_amount_rows(mapped_transactions, amount_issues)
        # Exact mappings prefill blank Accounts before the keyword suggestions.
        # Applied only here — Review & Categorise reruns never reapply mappings.
        mapped_transactions = apply_exact_mappings(
            mapped_transactions,
            client_setup["client_id"],
            global_mapping,
            client_mapping,
            WTB_MASTER,
        )
        mapped_transactions = apply_transaction_suggestions(mapped_transactions)
        mapped_transactions = apply_vat_rate_suggestions(mapped_transactions, client_setup)
        st.session_state.standardised_transactions = calculate_vat_amounts(mapped_transactions)
        st.session_state.manual_vat_transaction_ids = []
        st.session_state.journal_entries = None
        st.session_state.active_engagement_key = None
        clear_reporting_results()
        st.success("Column mapping applied. Review the standardised transactions below.")

if st.session_state.get("standardised_transactions") is not None:
    render_review_and_reporting(client_setup)
elif uploaded_file is None:
    st.info("Complete Client Setup above, then upload a CSV or Excel file to get started.")

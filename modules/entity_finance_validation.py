"""Pure validation and taxonomy helpers for Entity Finance foundations."""

from __future__ import annotations

import math
import re
from datetime import date
from numbers import Real
from typing import Any

from modules.entity_finance_models import (
    ENTITY_FINANCE_CONFIG_VERSION,
    FXMethod,
    EntityScope,
    EntityType,
    TransactionNature,
    TransferMatchStatus,
    SUPPORTED_CURRENCIES,
    default_entity_labels,
)


DEFAULT_ENTITY_STATUSES = {"Planned", "Open", "Completed", "Cancelled"}
DEFAULT_ACCOUNT_TYPES = {"Bank", "Credit Card", "Payment Processor", "Cash", "Other"}
OUTPUT_OPTIONS = {
    "Executive Dashboard", "Entity Summary", "Monthly Profit Summary",
    "Bank and Currency Balances", "Transaction Log", "Expense Category Summary",
    "Missing Entity Queue", "Duplicate Review Queue", "Accountant Export", "Instructions Sheet",
}
ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TRANSACTION_RULE_BOOLEAN_FIELDS = ("require_entity_id_for_entity_scope",)
DATA_QUALITY_BOOLEAN_FIELDS = (
    "require_entity_id",
    "detect_missing_entity_ids",
    "detect_potential_duplicates",
    "detect_inactive_entity_usage",
    "detect_unknown_bank_accounts",
    "detect_missing_fx_rates",
    "detect_loss_making_entities",
)
WORKBOOK_BOOLEAN_FIELDS = (
    "protect_formula_cells",
    "allow_input_cell_editing",
    "include_instructions_sheet",
    "highlight_required_input_cells",
    "highlight_unresolved_transactions",
)


def normalized_identifier(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().casefold()


def require_nonblank_string(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string.")
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field} cannot be blank.")
    return normalized


def normalize_currency(value: Any, field: str) -> str:
    """Return one canonical supported currency code."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string currency code.")
    normalized = value.strip().upper()
    if not normalized:
        raise ValueError(f"{field} cannot be blank.")
    if normalized not in SUPPORTED_CURRENCIES:
        raise ValueError(f"{field} is not a supported currency.")
    return normalized


def normalize_iso_date(value: Any, field: str, *, required: bool) -> str | None:
    """Validate and normalize an exact persisted YYYY-MM-DD date."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD string.")
    normalized = value.strip()
    if not normalized:
        if required:
            raise ValueError(f"{field} is required.")
        return None
    if not ISO_DATE_PATTERN.fullmatch(normalized):
        raise ValueError(f"{field} must use exact YYYY-MM-DD format.")
    try:
        parsed = date.fromisoformat(normalized)
    except ValueError as error:
        raise ValueError(f"{field} is not a valid calendar date.") from error
    return parsed.isoformat()


def validate_reporting_period(start: Any, end: Any) -> tuple[str, str]:
    """Return a normalized required reporting period with valid ordering."""
    normalized_start = normalize_iso_date(start, "Reporting Period Start", required=True)
    normalized_end = normalize_iso_date(end, "Reporting Period End", required=True)
    if normalized_start is None or normalized_end is None:  # pragma: no cover - type narrowing
        raise ValueError("Reporting period dates are required.")
    if normalized_start > normalized_end:
        raise ValueError("Reporting Period Start cannot be after Reporting Period End.")
    return normalized_start, normalized_end


def require_boolean(value: Any, field: str) -> bool:
    """Accept only actual bool values without integer/string coercion."""
    if type(value) is not bool:
        raise ValueError(f"{field} must be a boolean.")
    return value


def require_finite_number(
    value: Any, field: str, *, greater_than_zero: bool = False
) -> float:
    """Return a finite real number while explicitly rejecting bool."""
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{field} must be numeric.")
    normalized = float(value)
    if not math.isfinite(normalized):
        raise ValueError(f"{field} must be finite.")
    if greater_than_zero and normalized <= 0:
        raise ValueError(f"{field} must be greater than zero.")
    return normalized


def _require_dict(value: Any, field: str) -> dict[str, Any]:
    if type(value) is not dict:
        raise ValueError(f"{field} must be an object.")
    return value


def _require_list(value: Any, field: str) -> list[Any]:
    if type(value) is not list:
        raise ValueError(f"{field} must be a list.")
    return value


def _require_record(value: Any, field: str, index: int) -> dict[str, Any]:
    if type(value) is not dict:
        raise ValueError(f"{field} item {index + 1} must be an object.")
    return value


def _validate_boolean_values(
    section: dict[str, Any], field: str, required_fields: tuple[str, ...]
) -> None:
    missing = [key for key in required_fields if key not in section]
    if missing:
        raise ValueError(f"{field} is missing required boolean fields: {', '.join(missing)}.")
    for key, value in section.items():
        section[key] = require_boolean(value, f"{field}.{key}")


def validate_entity_labels(labels: dict[str, Any]) -> None:
    entity_type = require_nonblank_string(labels.get("entity_type"), "Entity type")
    if entity_type not in {item.value for item in EntityType}:
        raise ValueError("Entity type is invalid.")
    labels["entity_type"] = entity_type
    for field in ("singular_label", "plural_label", "id_label", "name_label"):
        labels[field] = require_nonblank_string(
            labels.get(field), f"Entity {field.replace('_', ' ')}"
        )
    if entity_type != EntityType.CUSTOM.value:
        expected = default_entity_labels(entity_type)
        if labels["singular_label"].strip() != expected.singular_label:
            raise ValueError("Predefined entity labels must match their selected entity type.")


def validate_entity_master(
    records: list[Any], supported_currencies: set[str], statuses: set[str] | None = None
) -> None:
    valid_statuses = statuses or DEFAULT_ENTITY_STATUSES
    identifiers: set[str] = set()
    for index, item in enumerate(records):
        record = _require_record(item, "entity_master", index)
        raw_entity_id = require_nonblank_string(record.get("entity_id"), "Entity ID")
        entity_id = normalized_identifier(raw_entity_id)
        if entity_id in identifiers:
            raise ValueError("Entity ID must be unique after normalization.")
        identifiers.add(entity_id)
        record["entity_id"] = raw_entity_id
        record["entity_name"] = require_nonblank_string(
            record.get("entity_name"), "Entity Name"
        )
        entity_type = require_nonblank_string(record.get("entity_type"), "Entity Type")
        if entity_type not in {item.value for item in EntityType}:
            raise ValueError("Entity Type is invalid.")
        record["entity_type"] = entity_type
        status = require_nonblank_string(record.get("status"), "Entity Status")
        if status not in valid_statuses:
            raise ValueError("Entity status is invalid.")
        record["status"] = status
        currency = normalize_currency(record.get("default_currency"), "Entity default currency")
        if currency not in supported_currencies:
            raise ValueError("Entity default currency must be configured.")
        record["default_currency"] = currency
        start = normalize_iso_date(record.get("start_date", ""), "Entity Start Date", required=False)
        end = normalize_iso_date(record.get("end_date", ""), "Entity End Date", required=False)
        if start and end and start > end:
            raise ValueError("Entity Start Date cannot be after End Date.")
        record["start_date"] = start or ""
        record["end_date"] = end or ""
        record["active"] = require_boolean(record.get("active"), "Entity Active")


def validate_bank_accounts(accounts: list[Any], supported_currencies: set[str]) -> None:
    identifiers: set[str] = set()
    for index, item in enumerate(accounts):
        account = _require_record(item, "bank_accounts", index)
        raw_account_id = require_nonblank_string(account.get("account_id"), "Bank Account ID")
        account_id = normalized_identifier(raw_account_id)
        if account_id in identifiers:
            raise ValueError("Bank Account ID must be unique.")
        identifiers.add(account_id)
        account["account_id"] = raw_account_id
        account["account_name"] = require_nonblank_string(
            account.get("account_name"), "Bank Account Name"
        )
        currency = normalize_currency(account.get("currency"), "Bank account currency")
        if currency not in supported_currencies:
            raise ValueError("Bank account currency must be configured.")
        account["currency"] = currency
        account_type = require_nonblank_string(account.get("account_type"), "Bank Account Type")
        if account_type not in DEFAULT_ACCOUNT_TYPES:
            raise ValueError("Bank account type is invalid.")
        account["account_type"] = account_type
        account["opening_balance"] = require_finite_number(
            account.get("opening_balance"), "Opening Balance"
        )
        account["opening_balance_date"] = normalize_iso_date(
            account.get("opening_balance_date"), "Opening Balance Date", required=True
        )
        account["active"] = require_boolean(account.get("active"), "Bank Account Active")


def validate_fx_rates(rates: list[Any], supported_currencies: set[str]) -> None:
    for index, item in enumerate(rates):
        rate = _require_record(item, "fx_rates", index)
        from_currency = normalize_currency(rate.get("from_currency"), "FX from currency")
        to_currency = normalize_currency(rate.get("to_currency"), "FX to currency")
        if from_currency not in supported_currencies or to_currency not in supported_currencies:
            raise ValueError("FX currencies must be configured.")
        if from_currency == to_currency:
            raise ValueError("FX currencies must differ.")
        rate["from_currency"] = from_currency
        rate["to_currency"] = to_currency
        rate["rate"] = require_finite_number(
            rate.get("rate"), "FX rate", greater_than_zero=True
        )
        rate["effective_date"] = normalize_iso_date(
            rate.get("effective_date"), "FX effective date", required=True
        )
        rate["rate_type"] = require_nonblank_string(rate.get("rate_type"), "FX rate type")


def validate_entity_finance_config(config: dict[str, Any]) -> None:
    """Reject unknown/malformed configuration rather than silently corrupting it."""
    if type(config) is not dict or config.get("version") != ENTITY_FINANCE_CONFIG_VERSION:
        raise ValueError("Unsupported Entity Finance configuration version.")
    required = {"business", "entity_labels", "profitability", "bank_accounts", "currencies", "fx_rates", "entity_master", "entity_status_options", "transaction_rules", "data_quality", "output_preferences", "workbook_preferences"}
    unknown = set(config) - required - {"version"}
    if unknown or required - set(config):
        raise ValueError("Entity Finance configuration fields are invalid.")
    business = _require_dict(config["business"], "business")
    labels = _require_dict(config["entity_labels"], "entity_labels")
    profitability = _require_dict(config["profitability"], "profitability")
    bank_accounts = _require_list(config["bank_accounts"], "bank_accounts")
    currencies = _require_dict(config["currencies"], "currencies")
    fx_rates = _require_list(config["fx_rates"], "fx_rates")
    entity_master = _require_list(config["entity_master"], "entity_master")
    statuses = _require_list(config["entity_status_options"], "entity_status_options")
    transaction_rules = _require_dict(config["transaction_rules"], "transaction_rules")
    data_quality = _require_dict(config["data_quality"], "data_quality")
    output_preferences = _require_list(config["output_preferences"], "output_preferences")
    workbook_preferences = _require_dict(config["workbook_preferences"], "workbook_preferences")
    business["financial_year_start"] = normalize_iso_date(
        business.get("financial_year_start"), "Financial Year Start", required=True
    )
    if business.get("accounting_basis") != "Cash Basis":
        raise ValueError("Only Cash Basis is supported in this phase.")
    base = normalize_currency(currencies.get("base_currency"), "Base Currency")
    supported = currencies.get("supported_transaction_currencies")
    if type(supported) is not list:
        raise ValueError("Supported transaction currencies must be a list.")
    normalized_supported = [
        normalize_currency(item, "Supported transaction currency") for item in supported
    ]
    if len(set(normalized_supported)) != len(normalized_supported):
        raise ValueError("Supported transaction currencies must not contain duplicates.")
    if base not in normalized_supported:
        raise ValueError("Base Currency must be included in supported transaction currencies.")
    currencies["base_currency"] = base
    currencies["supported_transaction_currencies"] = normalized_supported
    supported_set = set(normalized_supported)
    fx_method = currencies.get("fx_method")
    if not isinstance(fx_method, str) or fx_method not in {item.value for item in FXMethod}:
        raise ValueError("FX Method is invalid.")
    validate_entity_labels(labels)
    if not isinstance(statuses, list) or not statuses or any(not isinstance(item, str) or not item.strip() for item in statuses):
        raise ValueError("Entity status options are invalid.")
    normalized_statuses = [item.strip() for item in statuses]
    config["entity_status_options"] = normalized_statuses
    validate_entity_master(entity_master, supported_set, set(normalized_statuses))
    validate_bank_accounts(bank_accounts, supported_set)
    validate_fx_rates(fx_rates, supported_set)
    if any(not isinstance(item, str) for item in output_preferences):
        raise ValueError("Output preferences must contain strings.")
    if not set(output_preferences).issubset(OUTPUT_OPTIONS):
        raise ValueError("Output preferences are invalid.")
    profitability["track_entity_profitability"] = require_boolean(
        profitability.get("track_entity_profitability"), "profitability.track_entity_profitability"
    )
    profitability["include_overheads_in_entity_margin"] = require_boolean(
        profitability.get("include_overheads_in_entity_margin"),
        "profitability.include_overheads_in_entity_margin",
    )
    _validate_boolean_values(
        transaction_rules, "transaction_rules", TRANSACTION_RULE_BOOLEAN_FIELDS
    )
    _validate_boolean_values(data_quality, "data_quality", DATA_QUALITY_BOOLEAN_FIELDS)
    _validate_boolean_values(
        workbook_preferences, "workbook_preferences", WORKBOOK_BOOLEAN_FIELDS
    )


def can_consolidate_currencies(config: dict[str, Any]) -> bool:
    """Return whether the configured method permits future consolidation in principle."""
    if type(config) is not dict:
        raise ValueError("Entity Finance configuration must be an object.")
    currencies = _require_dict(config.get("currencies"), "currencies")
    method = currencies.get("fx_method")
    if not isinstance(method, str) or method not in {item.value for item in FXMethod}:
        raise ValueError("FX Method is invalid.")
    return method != FXMethod.NO_CONSOLIDATED_CONVERSION.value


def validate_transaction_taxonomy(nature: str, scope: str, entity_id: str | None = None) -> None:
    """Validate future Entity Finance classifications without posting anything."""
    try:
        typed_nature = TransactionNature(nature)
        typed_scope = EntityScope(scope)
    except ValueError as error:
        raise ValueError("Transaction nature or scope is invalid.") from error
    needs_entity = typed_nature in {TransactionNature.REVENUE, TransactionNature.DIRECT_ENTITY_EXPENSE}
    if needs_entity and typed_scope is not EntityScope.ENTITY:
        raise ValueError("Entity revenue and direct entity expense require Entity scope.")
    if needs_entity and not normalized_identifier(entity_id):
        raise ValueError("This transaction requires an Entity ID.")
    if typed_nature is TransactionNature.INTERNAL_TRANSFER and typed_scope is not EntityScope.TRANSFER:
        raise ValueError("Internal transfers require Transfer scope.")
    if typed_nature in {TransactionNature.OWNER_CONTRIBUTION, TransactionNature.OWNER_WITHDRAWAL} and typed_scope is not EntityScope.OWNER:
        raise ValueError("Owner transactions require Owner scope.")


def counts_toward_operating_profit(nature: str) -> bool:
    """Only true operating categories may later affect revenue/expense profit."""
    return nature in {
        TransactionNature.REVENUE.value,
        TransactionNature.DIRECT_ENTITY_EXPENSE.value,
        TransactionNature.GENERAL_BUSINESS_EXPENSE.value,
        TransactionNature.REFUND.value,
        TransactionNature.CHARGEBACK.value,
    }


def validate_internal_transfer(transfer: dict[str, Any], supported_currencies: set[str]) -> None:
    transfer = _require_dict(transfer, "internal_transfer")
    transfer["transfer_pair_id"] = require_nonblank_string(
        transfer.get("transfer_pair_id"), "Transfer Pair ID"
    )
    source_account = require_nonblank_string(
        transfer.get("source_account"), "Transfer source account"
    )
    destination_account = require_nonblank_string(
        transfer.get("destination_account"), "Transfer destination account"
    )
    if normalized_identifier(source_account) == normalized_identifier(destination_account):
        raise ValueError("Transfer accounts must differ.")
    transfer["source_account"] = source_account
    transfer["destination_account"] = destination_account
    source_currency = normalize_currency(transfer.get("source_currency"), "Transfer source currency")
    destination_currency = normalize_currency(transfer.get("destination_currency"), "Transfer destination currency")
    if source_currency not in supported_currencies or destination_currency not in supported_currencies:
        raise ValueError("Transfer currencies must be configured.")
    transfer["source_currency"] = source_currency
    transfer["destination_currency"] = destination_currency
    transfer["source_amount"] = require_finite_number(
        transfer.get("source_amount"), "Transfer source amount", greater_than_zero=True
    )
    transfer["destination_amount"] = require_finite_number(
        transfer.get("destination_amount"), "Transfer destination amount", greater_than_zero=True
    )
    if "fx_difference_fee" in transfer:
        transfer["fx_difference_fee"] = require_finite_number(
            transfer["fx_difference_fee"], "Transfer FX difference / fee"
        )
    match_status = require_nonblank_string(transfer.get("match_status"), "Transfer Match Status")
    if match_status not in {item.value for item in TransferMatchStatus}:
        raise ValueError("Transfer Match Status is invalid.")
    transfer["match_status"] = match_status
    transfer["transfer_date"] = normalize_iso_date(
        transfer.get("transfer_date"), "Transfer Date", required=True
    )

"""Typed, reusable Entity Finance configuration models and taxonomy."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from enum import StrEnum
from typing import Any


ENTITY_FINANCE_CONFIG_VERSION = 1
SUPPORTED_CURRENCIES = ("CAD", "USD", "EUR", "GBP", "HKD", "CNY")


class EntityType(StrEnum):
    TRIP = "Trip"
    PROJECT = "Project"
    CLIENT = "Client"
    ENGAGEMENT = "Engagement"
    EVENT = "Event"
    PROPERTY = "Property"
    CAMPAIGN = "Campaign"
    MATTER_CASE = "Matter / Case"
    PORTFOLIO_COMPANY = "Portfolio Company"
    CUSTOM = "Custom"


class FXMethod(StrEnum):
    MANUAL_TRANSACTION_RATE = "Manual Transaction Rate"
    MANUAL_PERIOD_RATE = "Manual Period Rate"
    NO_CONSOLIDATED_CONVERSION = "No Consolidated Conversion"


class TransactionDirection(StrEnum):
    MONEY_IN = "Money In"
    MONEY_OUT = "Money Out"


class TransactionNature(StrEnum):
    REVENUE = "Revenue"
    DIRECT_ENTITY_EXPENSE = "Direct Entity Expense"
    GENERAL_BUSINESS_EXPENSE = "General Business Expense"
    INTERNAL_TRANSFER = "Internal Transfer"
    REFUND = "Refund"
    CHARGEBACK = "Chargeback"
    OWNER_CONTRIBUTION = "Owner Contribution"
    OWNER_WITHDRAWAL = "Owner Withdrawal"
    OPENING_BALANCE = "Opening Balance"
    OTHER = "Other"
    UNASSIGNED = "Unassigned"


class EntityScope(StrEnum):
    ENTITY = "Entity"
    GENERAL_BUSINESS = "General Business"
    TRANSFER = "Transfer"
    OWNER = "Owner"
    UNASSIGNED = "Unassigned"


class TransferMatchStatus(StrEnum):
    UNMATCHED = "Unmatched"
    SUGGESTED = "Suggested"
    CONFIRMED = "Confirmed"


ENTITY_LABEL_DEFAULTS: dict[EntityType, tuple[str, str, str, str]] = {
    EntityType.TRIP: ("Trip", "Trips", "Trip ID", "Trip Name"),
    EntityType.PROJECT: ("Project", "Projects", "Project ID", "Project Name"),
    EntityType.CLIENT: ("Client", "Clients", "Client ID", "Client Name"),
    EntityType.ENGAGEMENT: ("Engagement", "Engagements", "Engagement ID", "Engagement Name"),
    EntityType.EVENT: ("Event", "Events", "Event ID", "Event Name"),
    EntityType.PROPERTY: ("Property", "Properties", "Property ID", "Property Name"),
    EntityType.CAMPAIGN: ("Campaign", "Campaigns", "Campaign ID", "Campaign Name"),
    EntityType.MATTER_CASE: ("Matter", "Matters", "Matter ID", "Matter Name"),
    EntityType.PORTFOLIO_COMPANY: ("Portfolio Company", "Portfolio Companies", "Portfolio Company ID", "Portfolio Company Name"),
}


@dataclass(frozen=True)
class EntityLabels:
    entity_type: str
    singular_label: str
    plural_label: str
    id_label: str
    name_label: str


@dataclass(frozen=True)
class EntityRecord:
    entity_id: str
    entity_name: str
    entity_type: str
    status: str
    start_date: str | None = None
    end_date: str | None = None
    counterparty: str = ""
    default_currency: str = ""
    notes: str = ""
    active: bool = True


@dataclass(frozen=True)
class BankAccount:
    account_id: str
    account_name: str
    institution: str
    currency: str
    opening_balance: float
    opening_balance_date: str
    account_type: str
    active: bool = True


@dataclass(frozen=True)
class FXRate:
    from_currency: str
    to_currency: str
    rate: float
    effective_date: str
    rate_type: str
    source_notes: str = ""


@dataclass(frozen=True)
class InternalTransfer:
    transfer_pair_id: str
    source_account: str
    destination_account: str
    source_amount: float
    destination_amount: float
    source_currency: str
    destination_currency: str
    transfer_date: str
    fx_difference_fee: float = 0.0
    match_status: str = TransferMatchStatus.UNMATCHED


@dataclass(frozen=True)
class EntityFinanceTransactionFields:
    """Fields reserved for a later normalized Entity Finance transaction model."""
    transaction_direction: str
    transaction_nature: str
    entity_scope: str
    entity_id: str | None = None
    original_currency: str | None = None
    original_amount: float | None = None
    exchange_rate: float | None = None
    base_currency: str | None = None
    base_currency_amount: float | None = None
    related_transaction_id: str | None = None
    related_entity_id: str | None = None
    refund_chargeback_reason: str | None = None


def default_entity_labels(entity_type: str) -> EntityLabels:
    """Return generic labels for a selected predefined entity type."""
    try:
        typed = EntityType(entity_type)
    except ValueError as error:
        raise ValueError("Unknown entity type.") from error
    if typed is EntityType.CUSTOM:
        return EntityLabels("Custom", "", "", "", "")
    singular, plural, identifier, name = ENTITY_LABEL_DEFAULTS[typed]
    return EntityLabels(typed.value, singular, plural, identifier, name)


def default_entity_finance_config() -> dict[str, Any]:
    """Return a versioned, JSON-safe configuration with safe future-check defaults."""
    labels = asdict(default_entity_labels(EntityType.TRIP))
    return {
        "version": ENTITY_FINANCE_CONFIG_VERSION,
        "business": {
            "financial_year_start": date.today().replace(month=1, day=1).isoformat(),
            "accounting_basis": "Cash Basis",
        },
        "entity_labels": labels,
        "profitability": {
            "track_entity_profitability": True,
            "direct_cost_label": "Direct Costs",
            "overhead_label": "Business Overheads",
            "include_overheads_in_entity_margin": False,
            "default_unassigned_entity_behavior": "Keep visible for review",
        },
        "bank_accounts": [],
        "currencies": {
            "base_currency": "CAD",
            "supported_transaction_currencies": ["CAD"],
            "fx_method": FXMethod.MANUAL_TRANSACTION_RATE.value,
        },
        "fx_rates": [],
        "entity_master": [],
        "entity_status_options": ["Planned", "Open", "Completed", "Cancelled"],
        "transaction_rules": {"require_entity_id_for_entity_scope": True},
        "data_quality": {
            "require_entity_id": True,
            "detect_missing_entity_ids": True,
            "detect_potential_duplicates": True,
            "detect_inactive_entity_usage": True,
            "detect_unknown_bank_accounts": True,
            "detect_missing_fx_rates": True,
            "detect_loss_making_entities": True,
        },
        "output_preferences": ["Executive Dashboard", "Entity Summary", "Transaction Log"],
        "workbook_preferences": {
            "protect_formula_cells": True,
            "allow_input_cell_editing": True,
            "include_instructions_sheet": True,
            "highlight_required_input_cells": True,
            "highlight_unresolved_transactions": True,
        },
    }


def as_jsonable(value: Any) -> Any:
    """Convert dataclasses and dates into a configuration-safe plain structure."""
    if hasattr(value, "__dataclass_fields__"):
        return as_jsonable(asdict(value))
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): as_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [as_jsonable(item) for item in value]
    if isinstance(value, StrEnum):
        return value.value
    return value

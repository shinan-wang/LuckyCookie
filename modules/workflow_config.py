"""Workflow selection and safe, workflow-aware wizard definitions."""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class WorkflowType(StrEnum):
    ACCOUNTING_REVIEW = "Accounting Review"
    ENTITY_FINANCE = "Entity Finance"


ACCOUNTING_REVIEW_STEPS = (
    (0, "Client Setup", "Setup"),
    (1, "Upload Transactions", "Upload"),
    (2, "Map Columns", "Map"),
    (3, "Review & Categorise", "Review"),
    (4, "Journal & Reports", "Reports"),
    (5, "Export Working Paper", "Export"),
)

ENTITY_FINANCE_STEPS = (
    (0, "Entity Finance Setup", "Setup"),
    (1, "Upload Transactions", "Upload"),
    (2, "Map Columns", "Map"),
    (3, "Match & Categorise", "Match"),
    (4, "Review Exceptions", "Exceptions"),
    (5, "Dashboard & Reports", "Reports"),
    (6, "Download Workbook", "Download"),
)


def workflow_type_from_setup(setup: dict[str, Any] | None) -> WorkflowType:
    """Default only missing legacy values; reject explicit malformed values."""
    if setup is None or "workflow_type" not in setup:
        return WorkflowType.ACCOUNTING_REVIEW
    value = setup["workflow_type"]
    if not isinstance(value, str) or not value.strip():
        raise ValueError("workflow_type must be a supported non-blank string.")
    try:
        return WorkflowType(value)
    except ValueError as error:
        raise ValueError(f"Unsupported workflow_type: {value!r}.") from error


def wizard_steps_for_workflow(setup: dict[str, Any] | None) -> tuple[tuple[int, str, str], ...]:
    """Choose explicit steps without changing the Accounting Review plan."""
    if workflow_type_from_setup(setup) is WorkflowType.ENTITY_FINANCE:
        return ENTITY_FINANCE_STEPS
    return ACCOUNTING_REVIEW_STEPS


def workflow_change_requires_reset(previous: dict[str, Any], current: dict[str, Any]) -> bool:
    """Workflow outputs are incompatible and must never be mixed."""
    return bool(previous) and workflow_type_from_setup(previous) != workflow_type_from_setup(current)

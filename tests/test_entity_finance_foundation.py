"""Pure regression tests for reusable Entity Finance foundations."""

from copy import deepcopy
from datetime import date
import json
import math
from pathlib import Path
from typing import Any, cast

import pandas as pd
import pytest

from modules.entity_finance_models import (
    SUPPORTED_CURRENCIES,
    default_entity_finance_config,
    default_entity_labels,
)
from modules.entity_finance_validation import (
    can_consolidate_currencies,
    counts_toward_operating_profit,
    normalize_currency,
    normalize_iso_date,
    require_boolean,
    require_finite_number,
    validate_entity_finance_config,
    validate_internal_transfer,
    validate_reporting_period,
    validate_transaction_taxonomy,
)
from modules.workflow_config import (
    ACCOUNTING_REVIEW_STEPS,
    ENTITY_FINANCE_STEPS,
    WorkflowType,
    wizard_steps_for_workflow,
    workflow_type_from_setup,
    workflow_change_requires_reset,
)
from modules.engagement import (
    CLIENT_SETUP_FILENAME,
    STANDARD_COLUMNS,
    load_engagement,
    resolve_engagement_dir,
    save_engagement,
)


def configured_entity_finance():
    config = default_entity_finance_config()
    config["entity_master"] = [{
        "entity_id": "T-001", "entity_name": "Spring Tour", "entity_type": "Trip",
        "status": "Open", "start_date": "2026-04-01", "end_date": "2026-04-05",
        "default_currency": "CAD", "active": True,
    }]
    config["bank_accounts"] = [{
        "account_id": "wise-cad", "account_name": "Wise CAD", "institution": "Wise",
        "currency": "CAD", "opening_balance": 125.0,
        "opening_balance_date": "2026-01-01", "account_type": "Bank", "active": True,
    }]
    return config


def entity_setup(config=None):
    return {
        "workflow_type": "Entity Finance",
        "client_id": "northstar",
        "client_company_name": "Northstar Ltd",
        "jurisdiction": "Ireland",
        "currency": "CAD",
        "period_start": date(2026, 1, 1),
        "period_end": date(2026, 12, 31),
        "entity_finance_config": config or configured_entity_finance(),
    }


def test_legacy_workflow_defaults_to_accounting_review_and_steps_unchanged():
    assert workflow_type_from_setup({}) is WorkflowType.ACCOUNTING_REVIEW
    assert wizard_steps_for_workflow({}) == ACCOUNTING_REVIEW_STEPS
    assert wizard_steps_for_workflow({"workflow_type": "Entity Finance"}) == ENTITY_FINANCE_STEPS
    assert workflow_change_requires_reset(
        {"workflow_type": "Accounting Review"}, {"workflow_type": "Entity Finance"}
    )


@pytest.mark.parametrize("value", ["", " ", None, [], 123, "banana", "Accounting"])
def test_explicit_invalid_workflow_type_is_rejected(value):
    with pytest.raises(ValueError, match="workflow_type"):
        workflow_type_from_setup({"workflow_type": value})


def test_explicit_valid_workflow_types_are_accepted():
    assert workflow_type_from_setup({"workflow_type": "Accounting Review"}) is WorkflowType.ACCOUNTING_REVIEW
    assert workflow_type_from_setup({"workflow_type": "Entity Finance"}) is WorkflowType.ENTITY_FINANCE


def test_predefined_and_custom_entity_labels_are_generic():
    project = default_entity_labels("Project")
    assert (project.singular_label, project.plural_label, project.id_label) == (
        "Project", "Projects", "Project ID"
    )
    custom = default_entity_labels("Custom")
    assert custom.singular_label == ""
    config = configured_entity_finance()
    config["entity_labels"] = {
        "entity_type": "Custom", "singular_label": "Site", "plural_label": "Sites",
        "id_label": "Site ID", "name_label": "Site Name",
    }
    config["entity_master"][0]["entity_type"] = "Custom"
    validate_entity_finance_config(config)


def test_entity_finance_config_validates_and_rejects_duplicate_or_bad_entities():
    config = configured_entity_finance()
    validate_entity_finance_config(config)
    duplicate = deepcopy(config)
    duplicate["entity_master"].append({**duplicate["entity_master"][0], "entity_id": " t-001 "})
    with pytest.raises(ValueError, match="unique"):
        validate_entity_finance_config(duplicate)
    invalid_date = deepcopy(config)
    invalid_date["entity_master"][0]["end_date"] = "2026-03-01"
    with pytest.raises(ValueError, match="cannot be after"):
        validate_entity_finance_config(invalid_date)


def test_bank_currency_fx_and_unknown_config_are_strictly_validated():
    config = configured_entity_finance()
    config["fx_rates"] = [{
        "from_currency": "USD", "to_currency": "CAD", "rate": 1.36,
        "effective_date": "2026-01-01", "rate_type": "Period", "source_notes": "Manual",
    }]
    config["currencies"]["supported_transaction_currencies"].append("USD")
    validate_entity_finance_config(config)
    invalid = deepcopy(config)
    invalid["bank_accounts"][0]["opening_balance"] = "125"
    with pytest.raises(ValueError, match="numeric"):
        validate_entity_finance_config(invalid)
    unknown = deepcopy(config)
    unknown["unexpected"] = True
    with pytest.raises(ValueError, match="fields"):
        validate_entity_finance_config(unknown)


@pytest.mark.parametrize(
    ("section", "replacement"),
    [
        ("business", []),
        ("business", "invalid"),
        ("entity_labels", None),
        ("profitability", []),
        ("bank_accounts", {}),
        ("currencies", "invalid"),
        ("fx_rates", {}),
        ("entity_master", "invalid"),
        ("transaction_rules", []),
        ("data_quality", []),
        ("output_preferences", "yes"),
        ("workbook_preferences", 123),
    ],
)
def test_malformed_nested_sections_raise_controlled_value_error(section, replacement):
    config = configured_entity_finance()
    config[section] = replacement
    with pytest.raises(ValueError, match=section):
        validate_entity_finance_config(config)


@pytest.mark.parametrize("section", ["bank_accounts", "fx_rates", "entity_master"])
@pytest.mark.parametrize("record", ["invalid", [], None, 123])
def test_malformed_list_records_raise_controlled_value_error(section, record):
    config = configured_entity_finance()
    config[section] = [record]
    with pytest.raises(ValueError, match="must be an object"):
        validate_entity_finance_config(config)


def test_non_dictionary_top_level_config_is_rejected():
    with pytest.raises(ValueError):
        validate_entity_finance_config(cast(dict[str, Any], []))


def test_date_validation_is_exact_normalized_and_ordered():
    assert normalize_iso_date(" 2026-01-01 ", "Date", required=True) == "2026-01-01"
    assert validate_reporting_period("2026-01-01", "2026-12-31") == (
        "2026-01-01", "2026-12-31"
    )
    for invalid in ("", "20260101", "01/01/2026", "2026-02-30", None, date(2026, 1, 1)):
        with pytest.raises(ValueError):
            normalize_iso_date(invalid, "Date", required=True)
    with pytest.raises(ValueError, match="cannot be after"):
        validate_reporting_period("2026-12-31", "2026-01-01")


def test_all_entity_finance_dates_validate_before_persistence():
    config = configured_entity_finance()
    config["business"]["financial_year_start"] = "2026-02-30"
    with pytest.raises(ValueError, match="Financial Year Start"):
        validate_entity_finance_config(config)

    for section, field in (
        ("bank_accounts", "opening_balance_date"),
        ("entity_master", "start_date"),
        ("entity_master", "end_date"),
    ):
        config = configured_entity_finance()
        config[section][0][field] = "01/01/2026"
        with pytest.raises(ValueError):
            validate_entity_finance_config(config)

    config = configured_entity_finance()
    config["currencies"]["supported_transaction_currencies"].append("USD")
    config["fx_rates"] = [{
        "from_currency": "USD", "to_currency": "CAD", "rate": 1.3,
        "effective_date": "invalid", "rate_type": "Period",
    }]
    with pytest.raises(ValueError, match="effective date"):
        validate_entity_finance_config(config)

    transfer = {
        "transfer_pair_id": "X-1", "source_account": "USD", "destination_account": "CAD",
        "source_amount": 10.0, "destination_amount": 13.0, "source_currency": "USD",
        "destination_currency": "CAD", "transfer_date": "01/01/2026",
        "match_status": "Confirmed",
    }
    with pytest.raises(ValueError, match="Transfer Date"):
        validate_internal_transfer(transfer, {"USD", "CAD"})


def test_currency_values_normalize_and_must_be_supported_and_configured(app_module):
    assert normalize_currency(" usd ", "Currency") == "USD"
    assert tuple(app_module.SUPPORTED_CURRENCIES) == SUPPORTED_CURRENCIES
    for invalid in ("", "XYZ", None, 123):
        with pytest.raises(ValueError):
            normalize_currency(invalid, "Currency")

    config = configured_entity_finance()
    config["currencies"] = {
        "base_currency": " cad ",
        "supported_transaction_currencies": [" cad ", "usd"],
        "fx_method": "Manual Transaction Rate",
    }
    config["bank_accounts"][0]["currency"] = " cad "
    config["entity_master"][0]["default_currency"] = "cad"
    validate_entity_finance_config(config)
    assert config["currencies"]["base_currency"] == "CAD"
    assert config["currencies"]["supported_transaction_currencies"] == ["CAD", "USD"]
    assert config["bank_accounts"][0]["currency"] == "CAD"
    assert config["entity_master"][0]["default_currency"] == "CAD"

    duplicate = deepcopy(config)
    duplicate["currencies"]["supported_transaction_currencies"] = ["CAD", " cad "]
    with pytest.raises(ValueError, match="duplicates"):
        validate_entity_finance_config(duplicate)
    missing_base = deepcopy(config)
    missing_base["currencies"]["supported_transaction_currencies"] = ["USD"]
    with pytest.raises(ValueError, match="Base Currency"):
        validate_entity_finance_config(missing_base)
    unconfigured_account = deepcopy(config)
    unconfigured_account["bank_accounts"][0]["currency"] = "EUR"
    with pytest.raises(ValueError, match="configured"):
        validate_entity_finance_config(unconfigured_account)
    unconfigured_entity = deepcopy(config)
    unconfigured_entity["entity_master"][0]["default_currency"] = "EUR"
    with pytest.raises(ValueError, match="configured"):
        validate_entity_finance_config(unconfigured_entity)
    same_pair = deepcopy(config)
    same_pair["fx_rates"] = [{
        "from_currency": "USD", "to_currency": "usd", "rate": 1.0,
        "effective_date": "2026-01-01", "rate_type": "Period",
    }]
    with pytest.raises(ValueError, match="must differ"):
        validate_entity_finance_config(same_pair)


@pytest.mark.parametrize("invalid", [0, 1, "true", "false", "yes", "", None, [], {}])
def test_boolean_validation_rejects_coercible_values(invalid):
    with pytest.raises(ValueError, match="boolean"):
        require_boolean(invalid, "Flag")
    config = configured_entity_finance()
    config["entity_master"][0]["active"] = invalid
    with pytest.raises(ValueError, match="boolean"):
        validate_entity_finance_config(config)


def test_real_booleans_are_accepted_for_all_switch_sections():
    assert require_boolean(True, "Flag") is True
    assert require_boolean(False, "Flag") is False
    config = configured_entity_finance()
    config["entity_master"][0]["active"] = False
    config["bank_accounts"][0]["active"] = False
    config["profitability"]["track_entity_profitability"] = False
    config["data_quality"]["detect_missing_fx_rates"] = False
    config["workbook_preferences"]["protect_formula_cells"] = False
    validate_entity_finance_config(config)


@pytest.mark.parametrize("invalid", [True, False, math.nan, math.inf, -math.inf, "1"])
def test_numeric_validation_rejects_bool_nonfinite_and_non_numeric(invalid):
    with pytest.raises(ValueError):
        require_finite_number(invalid, "Amount")
    config = configured_entity_finance()
    config["bank_accounts"][0]["opening_balance"] = invalid
    with pytest.raises(ValueError):
        validate_entity_finance_config(config)


def test_fx_rate_and_transfer_numeric_boundaries():
    assert require_finite_number(-125.5, "Opening Balance") == -125.5
    config = configured_entity_finance()
    config["currencies"]["supported_transaction_currencies"].append("USD")
    for invalid in (True, 0, -1, math.nan, math.inf):
        candidate = deepcopy(config)
        candidate["fx_rates"] = [{
            "from_currency": "USD", "to_currency": "CAD", "rate": invalid,
            "effective_date": "2026-01-01", "rate_type": "Period",
        }]
        with pytest.raises(ValueError):
            validate_entity_finance_config(candidate)

    transfer = {
        "transfer_pair_id": "X-1", "source_account": "usd", "destination_account": "cad",
        "source_amount": 10.0, "destination_amount": 13.0, "source_currency": "usd",
        "destination_currency": "cad", "transfer_date": "2026-01-01",
        "fx_difference_fee": -0.25, "match_status": "Confirmed",
    }
    validate_internal_transfer(transfer, {"USD", "CAD"})
    assert transfer["source_currency"] == "USD"
    for invalid in (True, 0, -1, math.nan, math.inf):
        candidate = dict(transfer, source_amount=invalid)
        with pytest.raises(ValueError):
            validate_internal_transfer(candidate, {"USD", "CAD"})


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ("Manual Transaction Rate", True),
        ("Manual Period Rate", True),
        ("No Consolidated Conversion", False),
    ],
)
def test_fx_methods_define_consolidation_permission(method, expected):
    config = configured_entity_finance()
    config["currencies"]["fx_method"] = method
    config["fx_rates"] = []
    validate_entity_finance_config(config)
    assert can_consolidate_currencies(config) is expected


@pytest.mark.parametrize("method", ["", "manual period rate", "Live Rate", None, 123])
def test_invalid_fx_methods_are_rejected(method):
    config = configured_entity_finance()
    config["currencies"]["fx_method"] = method
    with pytest.raises(ValueError, match="FX Method"):
        validate_entity_finance_config(config)


def test_taxonomy_excludes_non_operating_items_and_requires_entity_ids():
    with pytest.raises(ValueError, match="requires an Entity ID"):
        validate_transaction_taxonomy("Direct Entity Expense", "Entity")
    validate_transaction_taxonomy("General Business Expense", "General Business")
    validate_transaction_taxonomy("Internal Transfer", "Transfer")
    assert not counts_toward_operating_profit("Internal Transfer")
    assert not counts_toward_operating_profit("Opening Balance")
    assert not counts_toward_operating_profit("Owner Contribution")
    assert counts_toward_operating_profit("Refund")
    assert counts_toward_operating_profit("Chargeback")


def test_transfer_model_validation_uses_generic_accounts_and_currencies():
    transfer = {
        "transfer_pair_id": "X-1", "source_account": "wise-usd", "destination_account": "wise-cad",
        "source_amount": 100.0, "destination_amount": 136.0, "source_currency": "USD",
        "destination_currency": "CAD", "transfer_date": "2026-01-02", "match_status": "Confirmed",
    }
    validate_internal_transfer(transfer, {"CAD", "USD"})
    transfer["destination_account"] = "wise-usd"
    with pytest.raises(ValueError, match="must differ"):
        validate_internal_transfer(transfer, {"CAD", "USD"})


def test_entity_finance_config_round_trips_through_engagement_persistence(tmp_path):
    config = configured_entity_finance()
    config["business"]["financial_year_start"] = " 2026-01-01 "
    setup = entity_setup(config)
    key = save_engagement(setup, pd.DataFrame(columns=STANDARD_COLUMNS), storage_root=tmp_path)
    loaded = load_engagement(key, storage_root=tmp_path)
    assert loaded["client_setup"]["workflow_type"] == "Entity Finance"
    assert loaded["client_setup"]["entity_finance_config"] == config
    assert loaded["client_setup"]["entity_finance_config"]["business"]["financial_year_start"] == "2026-01-01"
    assert loaded["client_setup"]["period_start"] == "2026-01-01"


def test_persisted_setup_currency_must_match_normalized_base_currency(tmp_path):
    setup = entity_setup()
    setup["currency"] = " cad "
    key = save_engagement(
        setup, pd.DataFrame(columns=STANDARD_COLUMNS), storage_root=tmp_path
    )
    assert load_engagement(key, storage_root=tmp_path)["client_setup"]["currency"] == "CAD"

    mismatch = entity_setup()
    mismatch["currency"] = "USD"
    with pytest.raises(ValueError, match="must match"):
        save_engagement(
            mismatch,
            pd.DataFrame(columns=STANDARD_COLUMNS),
            storage_root=tmp_path / "mismatch",
        )


def test_malformed_config_fails_safely_during_save_and_load(tmp_path):
    malformed = configured_entity_finance()
    malformed["business"] = []
    with pytest.raises(ValueError, match="business"):
        save_engagement(
            entity_setup(malformed),
            pd.DataFrame(columns=STANDARD_COLUMNS),
            storage_root=tmp_path,
        )

    valid_setup = entity_setup()
    key = save_engagement(
        valid_setup, pd.DataFrame(columns=STANDARD_COLUMNS), storage_root=tmp_path
    )
    setup_path = resolve_engagement_dir(key, tmp_path) / CLIENT_SETUP_FILENAME
    payload = json.loads(setup_path.read_text(encoding="utf-8"))
    payload["entity_finance_config"]["currencies"] = "invalid"
    setup_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="currencies"):
        load_engagement(key, storage_root=tmp_path)


def test_readme_license_and_entity_finance_status_are_truthful():
    readme = Path("README.md").read_text(encoding="utf-8")
    assert "Private — personal use only" not in readme
    assert "Licensed under the MIT License" in readme
    assert "Experimental / Phase 1" in readme
    assert "Not yet available in Entity Finance" in readme
    assert "do not yet perform conversion" in readme


def test_entity_finance_future_steps_remain_locked_in_phase_one(app_module):
    setup = {
        "workflow_type": "Entity Finance", "client_id": "northstar", "client_company_name": "Northstar Ltd",
        "jurisdiction": "Ireland", "currency": "CAD", "period_start": date(2026, 1, 1),
        "period_end": date(2026, 12, 31), "entity_finance_config": configured_entity_finance(),
    }
    session = {"client_setup": setup, "wizard_current_step": app_module.WIZARD_STEP_EXPORT}
    assert app_module.is_client_setup_complete(setup)
    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_SETUP
    assert app_module.resolve_wizard_step(session) == app_module.WIZARD_STEP_SETUP

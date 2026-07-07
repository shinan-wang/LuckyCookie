"""Regression tests for the Mapping Library loader."""

import pytest
from openpyxl import load_workbook

from modules.mapping import (
    CLIENT_MAPPING_COLUMNS,
    GLOBAL_MAPPING_COLUMNS,
    load_client_mapping,
    load_global_mapping,
    load_mapping_library,
)
from tests.helpers import MAPPING_TEMPLATE, workbook_variant


def test_shipped_empty_mapping_library_loads(wtb_master):
    global_map, client_map = load_mapping_library(wtb_master=wtb_master)
    assert len(global_map) == 0 and len(client_map) == 0


def test_global_mapping_schema(wtb_master):
    global_map, _ = load_mapping_library(wtb_master=wtb_master)
    assert list(global_map.columns) == GLOBAL_MAPPING_COLUMNS


def test_client_mapping_schema(wtb_master):
    _, client_map = load_mapping_library(wtb_master=wtb_master)
    assert list(client_map.columns) == CLIENT_MAPPING_COLUMNS


def test_empty_worksheets_valid(wtb_master):
    global_map = load_global_mapping(wtb_master=wtb_master)
    client_map = load_client_mapping(wtb_master=wtb_master)
    assert global_map.empty and client_map.empty


def test_mapping_codes_remain_strings(tmp_path, wtb_master):
    wb = load_workbook(MAPPING_TEMPLATE)
    wb["Global Mapping"].append(["Bank Service Charge", "1200.10", "Yes", ""])
    wb["Client Mapping"].append(["acme_ltd", "Upwork Invoice", "1000.1", "Yes", ""])
    path = tmp_path / "mapping_with_codes.xlsx"
    wb.save(path)

    global_map = load_global_mapping(path, wtb_master=wtb_master)
    client_map = load_client_mapping(path, wtb_master=wtb_master)
    assert list(global_map["WTB Code"]) == ["1200.10"]
    assert list(client_map["WTB Code"]) == ["1000.1"]


def test_invalid_client_id_rejected(tmp_path, wtb_master):
    def add_row(wb):
        wb["Client Mapping"].append(["Acme Ltd", "Upwork Invoice", "1000.1", "Yes", ""])

    path = workbook_variant(MAPPING_TEMPLATE, add_row, tmp_path)
    with pytest.raises(ValueError, match="invalid Client ID"):
        load_client_mapping(path, wtb_master=wtb_master)


def test_duplicate_mappings_rejected(tmp_path, wtb_master):
    def add_rows(wb):
        wb["Global Mapping"].append(["Stripe Payout", "1000.3", "Yes", ""])
        wb["Global Mapping"].append(["  STRIPE   payout ", "1000.3", "Yes", ""])

    path = workbook_variant(MAPPING_TEMPLATE, add_rows, tmp_path)
    with pytest.raises(ValueError, match="duplicate mappings"):
        load_global_mapping(path, wtb_master=wtb_master)


def test_conflicting_mappings_rejected(tmp_path, wtb_master):
    def add_rows(wb):
        wb["Global Mapping"].append(["Stripe Payout", "1000.3", "Yes", ""])
        wb["Global Mapping"].append(["stripe PAYOUT", "1200.8", "Yes", ""])

    path = workbook_variant(MAPPING_TEMPLATE, add_rows, tmp_path)
    with pytest.raises(ValueError, match="conflicting mappings"):
        load_global_mapping(path, wtb_master=wtb_master)


def test_missing_wtb_code_rejected(tmp_path, wtb_master):
    def add_row(wb):
        wb["Global Mapping"].append(["Stripe Payout", "8888.8", "Yes", ""])

    path = workbook_variant(MAPPING_TEMPLATE, add_row, tmp_path)
    with pytest.raises(ValueError, match="do not exist in the WTB Master"):
        load_global_mapping(path, wtb_master=wtb_master)


def test_inactive_wtb_account_rejected(tmp_path, wtb_master):
    wtb_inactive = wtb_master.copy()
    wtb_inactive.loc[wtb_inactive["Code"] == "1200.1", "Active"] = "No"

    def add_row(wb):
        wb["Global Mapping"].append(["Google Workspace", "1200.1", "Yes", ""])

    path = workbook_variant(MAPPING_TEMPLATE, add_row, tmp_path)
    with pytest.raises(ValueError, match="inactive WTB accounts"):
        load_global_mapping(path, wtb_master=wtb_inactive)

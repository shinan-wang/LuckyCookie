"""Regression tests for the WTB Master loader."""

import pytest
from openpyxl import load_workbook

from modules.trial_balance import WTB_REQUIRED_COLUMNS, load_wtb_master
from tests.helpers import WTB_TEMPLATE, workbook_variant


def test_shipped_wtb_master_loads(wtb_master):
    assert len(wtb_master) == 25


def test_wtb_codes_remain_strings(wtb_master):
    assert all(isinstance(code, str) for code in wtb_master["Code"])


def test_wtb_code_1200_10_preserved(wtb_master):
    assert "1200.10" in set(wtb_master["Code"])


def test_wtb_required_schema(wtb_master):
    assert list(wtb_master.columns) == WTB_REQUIRED_COLUMNS


def test_wtb_missing_file_fails():
    with pytest.raises(ValueError, match="not found"):
        load_wtb_master("templates/does_not_exist.xlsx")


def test_wtb_missing_worksheet_fails(tmp_path):
    def rename_sheet(wb):
        wb["WTB Master"].title = "Wrong Sheet Name"

    path = workbook_variant(WTB_TEMPLATE, rename_sheet, tmp_path)
    with pytest.raises(ValueError, match="WTB Master"):
        load_wtb_master(path)


def test_wtb_missing_required_column_fails(tmp_path):
    path = workbook_variant(
        WTB_TEMPLATE,
        lambda wb: wb["WTB Master"].delete_cols(2),
        tmp_path,
    )
    with pytest.raises(ValueError, match="missing required columns"):
        load_wtb_master(path)


def test_wtb_duplicate_codes_rejected(tmp_path):
    path = workbook_variant(
        WTB_TEMPLATE,
        lambda wb: wb["WTB Master"].__setitem__("A3", "1000.1"),
        tmp_path,
    )
    with pytest.raises(ValueError, match="duplicate Codes"):
        load_wtb_master(path)


def test_wtb_duplicate_account_names_rejected(tmp_path):
    path = workbook_variant(
        WTB_TEMPLATE,
        lambda wb: wb["WTB Master"].__setitem__("B3", "Consulting Revenue"),
        tmp_path,
    )
    with pytest.raises(ValueError, match="duplicate Account Names"):
        load_wtb_master(path)


def test_wtb_invalid_active_rejected(tmp_path):
    path = workbook_variant(
        WTB_TEMPLATE,
        lambda wb: wb["WTB Master"].__setitem__("E2", "Maybe"),
        tmp_path,
    )
    with pytest.raises(ValueError, match="invalid Active values"):
        load_wtb_master(path)


def test_wtb_invalid_classification_rejected(tmp_path):
    path = workbook_variant(
        WTB_TEMPLATE,
        lambda wb: wb["WTB Master"].__setitem__("D2", "Income Statement"),
        tmp_path,
    )
    with pytest.raises(ValueError, match="P&L / Balance Sheet"):
        load_wtb_master(path)


def test_wtb_empty_sheet_rejected(tmp_path):
    path = workbook_variant(
        WTB_TEMPLATE,
        lambda wb: wb["WTB Master"].delete_rows(2, 30),
        tmp_path,
    )
    with pytest.raises(ValueError, match="no accounts"):
        load_wtb_master(path)

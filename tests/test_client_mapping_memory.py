"""Tests for the runtime mapping workbook and confirmed client memory."""

import shutil

import pandas as pd
import pytest

from modules.mapping import (
    DEFAULT_MAPPING_LIBRARY_PATH,
    MappingConflictError,
    apply_exact_mappings,
    ensure_runtime_mapping_library,
    load_mapping_library,
    remember_client_mapping,
)


def active_non_suspense_accounts(wtb_master):
    return wtb_master[
        (wtb_master["Active"] == "Yes")
        & (wtb_master["Account Name"] != "Suspense")
    ].head(2)


def test_first_use_copies_seed_without_modifying_it(tmp_path, wtb_master):
    seed = tmp_path / "seed.xlsx"
    runtime = tmp_path / "database" / "mapping_library.xlsx"
    shutil.copy2(DEFAULT_MAPPING_LIBRARY_PATH, seed)
    seed_bytes = seed.read_bytes()

    result = ensure_runtime_mapping_library(seed, runtime, wtb_master)

    assert result == runtime
    assert runtime.exists()
    assert seed.read_bytes() == seed_bytes
    load_mapping_library(runtime, wtb_master)


def test_existing_runtime_copy_wins_over_seed_changes(tmp_path, wtb_master):
    seed = tmp_path / "seed.xlsx"
    runtime = tmp_path / "database" / "mapping_library.xlsx"
    shutil.copy2(DEFAULT_MAPPING_LIBRARY_PATH, seed)
    ensure_runtime_mapping_library(seed, runtime, wtb_master)
    runtime_bytes = runtime.read_bytes()

    result = ensure_runtime_mapping_library(seed, runtime, wtb_master)

    assert result.read_bytes() == runtime_bytes


def test_remembered_mapping_reuses_existing_client_schema(tmp_path, wtb_master):
    runtime = tmp_path / "mapping_library.xlsx"
    shutil.copy2(DEFAULT_MAPPING_LIBRARY_PATH, runtime)
    account = active_non_suspense_accounts(wtb_master).iloc[0]

    remember_client_mapping(
        "acme_ltd",
        "Unique Vendor Payment",
        account["Code"],
        path=runtime,
        wtb_master=wtb_master,
    )
    _, client_mapping = load_mapping_library(runtime, wtb_master)

    assert list(client_mapping.columns) == [
        "Client ID",
        "Raw Description",
        "WTB Code",
        "Active",
        "Notes",
    ]
    assert len(client_mapping) == 1
    assert client_mapping.iloc[0]["WTB Code"] == account["Code"]

    transactions = pd.DataFrame(
        [{"Description": " unique   vendor payment ", "Account": "", "Rule Applied": "No"}]
    )
    global_mapping, client_mapping = load_mapping_library(runtime, wtb_master)
    mapped = apply_exact_mappings(
        transactions,
        "acme_ltd",
        global_mapping,
        client_mapping,
        wtb_master,
    )
    assert mapped.loc[0, "Account"] == account["Account Name"]
    assert mapped.loc[0, "Rule Applied"] == "Client Mapping"


def test_remember_is_idempotent_and_conflicts_require_overwrite(tmp_path, wtb_master):
    runtime = tmp_path / "mapping_library.xlsx"
    shutil.copy2(DEFAULT_MAPPING_LIBRARY_PATH, runtime)
    accounts = active_non_suspense_accounts(wtb_master)
    first = accounts.iloc[0]
    second = accounts.iloc[1]

    remember_client_mapping(
        "acme_ltd", "Vendor", first["Code"], path=runtime, wtb_master=wtb_master
    )
    remember_client_mapping(
        "acme_ltd", " vendor ", first["Code"], path=runtime, wtb_master=wtb_master
    )
    with pytest.raises(MappingConflictError):
        remember_client_mapping(
            "acme_ltd",
            "VENDOR",
            second["Code"],
            path=runtime,
            wtb_master=wtb_master,
        )

    remember_client_mapping(
        "acme_ltd",
        "VENDOR",
        second["Code"],
        path=runtime,
        wtb_master=wtb_master,
        overwrite=True,
    )
    _, client_mapping = load_mapping_library(runtime, wtb_master)
    assert len(client_mapping) == 1
    assert client_mapping.iloc[0]["WTB Code"] == second["Code"]


def test_seed_template_is_rejected_as_memory_target(wtb_master):
    account = active_non_suspense_accounts(wtb_master).iloc[0]
    with pytest.raises(ValueError, match="read-only"):
        remember_client_mapping(
            "acme_ltd",
            "Do not write",
            account["Code"],
            path=DEFAULT_MAPPING_LIBRARY_PATH,
            wtb_master=wtb_master,
        )

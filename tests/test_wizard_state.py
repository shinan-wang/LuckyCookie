"""Tests for the state-only workflow wizard gating helpers."""

from datetime import date
import pandas as pd


def valid_setup():
    return {
        "client_id": "acme_ltd",
        "client_company_name": "Acme Ltd",
        "client_type": "General Service Business",
        "jurisdiction": "Ireland",
        "currency": "EUR (€)",
        "vat_registered": "Yes",
        "default_vat_rate": "23%",
        "period_start": date(2026, 1, 1),
        "period_end": date(2026, 12, 31),
    }


def valid_transactions(app_module):
    row = {column: "" for column in app_module.STANDARD_COLUMNS}
    row.update(
        {
            "Transaction ID": "TX000001",
            "Date": "2026-01-01",
            "Description": "Consulting payment",
            "Reference": "REF-1",
            "Money In": 10.0,
            "Money Out": 0.0,
            "Amount": 10.0,
            "Currency": "EUR (€)",
            "Transaction Type": "Income",
            "Account": "Consulting Revenue",
            "VAT Rate": "No VAT",
            "VAT Amount": 0.0,
            "Net Amount": 10.0,
            "Review Status": "Reviewed",
            "Rule Applied": "No",
        }
    )
    return pd.DataFrame([row])


def valid_reports(app_module):
    journal = pd.DataFrame(
        [
            [1, "TX000001", "2026-01-01", "REF-1", "Consulting payment", "Bank", 10.0, "", 0.0, 10.0, 10.0],
            [1, "TX000001", "2026-01-01", "REF-1", "Consulting payment", "Consulting Revenue", "", 10.0, "", "", ""],
        ],
        columns=app_module.JOURNAL_COLUMNS,
    )
    general_ledger = pd.DataFrame(
        [
            ["2026-01-01", 1, "TX000001", "REF-1", "Consulting payment", "Bank", 10.0, 0.0, 10.0],
            ["2026-01-01", 1, "TX000001", "REF-1", "Consulting payment", "Consulting Revenue", 0.0, 10.0, -10.0],
        ],
        columns=app_module.GENERAL_LEDGER_COLUMNS,
    )
    trial_balance = pd.DataFrame(
        [
            ["1000.1", "Consulting Revenue", "Profit and Loss", "", 10.0, "", ""],
            ["1200.1", "Bank", "Balance Sheet", 10.0, "", "", ""],
        ],
        columns=app_module.TRIAL_BALANCE_COLUMNS,
    )
    return journal, general_ledger, trial_balance, app_module.validate_trial_balance(trial_balance)


def exportable_session(app_module, account="Consulting Revenue"):
    transactions = valid_transactions(app_module)
    transactions.loc[0, "Account"] = account
    journal, general_ledger, trial_balance, validation = valid_reports(app_module)
    session = {
        "client_setup": valid_setup(),
        "standardised_transactions": transactions,
        "journal_entries": journal,
        "general_ledger": general_ledger,
        "trial_balance": trial_balance,
        "trial_balance_validation": validation,
    }
    assert app_module.record_review_completion(session)
    session["wizard_report_snapshot"] = app_module.report_input_snapshot(session)
    session["wizard_report_output_snapshot"] = app_module.report_output_snapshot(session)
    return session


def test_new_session_starts_at_setup_with_future_steps_locked(app_module):
    session = {"client_setup": {}}

    assert app_module.resolve_wizard_step(session) == app_module.WIZARD_STEP_SETUP
    assert app_module.is_step_unlocked(session, app_module.WIZARD_STEP_SETUP)
    assert not app_module.is_step_unlocked(session, app_module.WIZARD_STEP_UPLOAD)


def test_setup_and_upload_gate_following_steps(app_module):
    session = {"client_setup": valid_setup()}

    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_UPLOAD
    session["raw_data"] = pd.DataFrame({"Date": ["2026-01-01"]})
    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_MAP


def test_mapping_review_and_reports_gate_later_steps(app_module):
    session = {
        "client_setup": valid_setup(),
        "raw_data": pd.DataFrame({"Date": ["2026-01-01"]}),
        "standardised_transactions": valid_transactions(app_module),
    }

    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_REVIEW
    assert app_module.record_review_completion(session)
    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_REPORTS
    journal, general_ledger, trial_balance, validation = valid_reports(app_module)
    session.update(
        {
            "journal_entries": journal,
            "general_ledger": general_ledger,
            "trial_balance": trial_balance,
            "trial_balance_validation": validation,
        }
    )
    session["wizard_report_snapshot"] = app_module.report_input_snapshot(session)
    session["wizard_report_output_snapshot"] = app_module.report_output_snapshot(session)
    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_EXPORT


def test_empty_or_malformed_reports_do_not_unlock_export(app_module):
    session = {
        "client_setup": valid_setup(),
        "raw_data": pd.DataFrame({"Date": ["2026-01-01"]}),
        "standardised_transactions": valid_transactions(app_module),
        "journal_entries": pd.DataFrame(columns=app_module.JOURNAL_COLUMNS),
        "general_ledger": pd.DataFrame(columns=app_module.GENERAL_LEDGER_COLUMNS),
        "trial_balance": pd.DataFrame(columns=app_module.TRIAL_BALANCE_COLUMNS),
        "trial_balance_validation": {"balanced": True},
    }
    assert app_module.record_review_completion(session)
    session["wizard_report_snapshot"] = app_module.report_input_snapshot(session)
    session["wizard_report_output_snapshot"] = app_module.report_output_snapshot(session)

    assert not app_module.current_reports_are_valid(session)
    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_REPORTS


def test_each_empty_or_malformed_report_is_rejected(app_module):
    journal, general_ledger, trial_balance, validation = valid_reports(app_module)
    for key, replacement in (
        ("journal_entries", pd.DataFrame(columns=app_module.JOURNAL_COLUMNS)),
        ("general_ledger", pd.DataFrame(columns=app_module.GENERAL_LEDGER_COLUMNS)),
        ("trial_balance", pd.DataFrame(columns=app_module.TRIAL_BALANCE_COLUMNS)),
        ("journal_entries", pd.DataFrame({"Entry No.": [1]})),
        ("general_ledger", pd.DataFrame({"Account": ["Bank"]})),
        ("trial_balance", pd.DataFrame({"Code": ["1000.1"]})),
    ):
        session = {
            "client_setup": valid_setup(),
            "raw_data": pd.DataFrame({"Date": ["2026-01-01"]}),
            "standardised_transactions": valid_transactions(app_module),
            "journal_entries": journal.copy(),
            "general_ledger": general_ledger.copy(),
            "trial_balance": trial_balance.copy(),
            "trial_balance_validation": validation.copy(),
        }
        session[key] = replacement
        assert app_module.record_review_completion(session)
        session["wizard_report_snapshot"] = app_module.report_input_snapshot(session)
        session["wizard_report_output_snapshot"] = app_module.report_output_snapshot(session)
        assert not app_module.current_reports_are_valid(session)


def test_incomplete_or_inconsistent_validation_is_rejected(app_module):
    journal, general_ledger, trial_balance, validation = valid_reports(app_module)
    session = {
        "client_setup": valid_setup(),
        "raw_data": pd.DataFrame({"Date": ["2026-01-01"]}),
        "standardised_transactions": valid_transactions(app_module),
        "journal_entries": journal,
        "general_ledger": general_ledger,
        "trial_balance": trial_balance,
        "trial_balance_validation": {"balanced": True},
    }
    assert app_module.record_review_completion(session)
    assert app_module.current_trial_balance_validation(session) is None

    inconsistent = validation.copy()
    inconsistent["total_current_year_debit"] = 999.0
    session["trial_balance_validation"] = inconsistent
    assert app_module.current_trial_balance_validation(session) is None

    session["trial_balance"].at[1, "Current Year Debit"] = 11.0
    session["trial_balance_validation"] = app_module.validate_trial_balance(
        session["trial_balance"]
    )
    assert app_module.current_trial_balance_validation(session) is None


def test_invalid_requested_step_is_clamped_to_highest_unlocked(app_module):
    session = {"client_setup": valid_setup(), "wizard_current_step": 99}

    assert app_module.resolve_wizard_step(session) == app_module.WIZARD_STEP_UPLOAD
    assert session["wizard_current_step"] == app_module.WIZARD_STEP_UPLOAD


def test_completed_steps_remain_navigable_without_clearing_state(app_module):
    transactions = valid_transactions(app_module)
    session = {
        "client_setup": valid_setup(),
        "raw_data": pd.DataFrame({"Date": ["2026-01-01"]}),
        "standardised_transactions": transactions,
        "wizard_current_step": app_module.WIZARD_STEP_SETUP,
    }
    assert app_module.record_review_completion(session)

    assert app_module.is_step_unlocked(session, app_module.WIZARD_STEP_SETUP)
    assert app_module.resolve_wizard_step(session) == app_module.WIZARD_STEP_SETUP
    assert session["standardised_transactions"] is transactions


def test_locked_future_step_cannot_be_reached_by_session_value(app_module):
    session = {
        "client_setup": valid_setup(),
        "wizard_current_step": app_module.WIZARD_STEP_EXPORT,
    }

    assert not app_module.is_step_unlocked(session, app_module.WIZARD_STEP_EXPORT)
    assert app_module.resolve_wizard_step(session) == app_module.WIZARD_STEP_UPLOAD


def test_loaded_normalized_work_resolves_to_review_step(app_module):
    session = {
        "client_setup": valid_setup(),
        "standardised_transactions": pd.DataFrame({"Transaction ID": ["TX000001"]}),
        "wizard_current_step": app_module.WIZARD_STEP_REVIEW,
    }

    assert app_module.resolve_wizard_step(session) == app_module.WIZARD_STEP_REVIEW


def test_stale_review_flag_or_journal_cannot_unlock_reports(app_module):
    session = {
        "client_setup": valid_setup(),
        "raw_data": pd.DataFrame({"Date": ["2026-01-01"]}),
        "standardised_transactions": valid_transactions(app_module),
        "wizard_review_complete": True,
        "journal_entries": pd.DataFrame({"Entry No.": [1]}),
    }

    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_REVIEW
    assert app_module.record_review_completion(session)
    session["standardised_transactions"].at[0, "Amount"] = 11.0

    assert not app_module.current_review_is_complete(session)
    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_REVIEW


def test_stale_reports_and_invalid_validation_cannot_unlock_export(app_module):
    session = {
        "client_setup": valid_setup(),
        "raw_data": pd.DataFrame({"Date": ["2026-01-01"]}),
        "standardised_transactions": valid_transactions(app_module),
    }
    journal, general_ledger, trial_balance, validation = valid_reports(app_module)
    session.update(
        {
            "journal_entries": journal,
            "general_ledger": general_ledger,
            "trial_balance": trial_balance,
            "trial_balance_validation": {"balanced": False},
        }
    )
    assert app_module.record_review_completion(session)
    session["wizard_report_snapshot"] = app_module.report_input_snapshot(session)
    assert not app_module.current_reports_are_valid(session)
    session["trial_balance_validation"] = validation
    session["wizard_report_output_snapshot"] = app_module.report_output_snapshot(session)
    assert app_module.current_reports_are_valid(session)
    session["standardised_transactions"].at[0, "Amount"] = 12.0

    assert not app_module.current_reports_are_valid(session)
    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_REVIEW


def test_report_object_drift_invalidates_matching_report_input_snapshot(app_module):
    session = {
        "client_setup": valid_setup(),
        "raw_data": pd.DataFrame({"Date": ["2026-01-01"]}),
        "standardised_transactions": valid_transactions(app_module),
    }
    journal, general_ledger, trial_balance, validation = valid_reports(app_module)
    session.update(
        {
            "journal_entries": journal,
            "general_ledger": general_ledger,
            "trial_balance": trial_balance,
            "trial_balance_validation": validation,
        }
    )
    assert app_module.record_review_completion(session)
    session["wizard_report_snapshot"] = app_module.report_input_snapshot(session)
    session["wizard_report_output_snapshot"] = app_module.report_output_snapshot(session)
    assert app_module.current_reports_are_valid(session)

    session["journal_entries"].at[0, "Debit"] = 11.0

    assert not app_module.current_reports_are_valid(session)


def test_ai_proposals_do_not_mark_review_complete(app_module):
    session = {
        "client_setup": valid_setup(),
        "raw_data": pd.DataFrame({"Date": ["2026-01-01"]}),
        "standardised_transactions": pd.DataFrame({"Transaction ID": ["TX000001"]}),
        "ai_classification_proposals": [{"transaction_id": "TX000001"}],
    }

    assert not app_module.current_review_is_complete(session)
    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_REVIEW


def test_review_readiness_requires_nonempty_normalized_transactions(app_module):
    session = {
        "client_setup": valid_setup(),
        "standardised_transactions": pd.DataFrame(columns=app_module.STANDARD_COLUMNS),
    }

    assert not app_module.current_review_is_ready(session)
    assert not app_module.record_review_completion(session)


def test_client_setup_currency_change_does_not_invalidate_downstream(app_module):
    previous = valid_setup()
    current = {**previous, "currency": "GBP (£)"}

    assert not app_module.client_setup_invalidates_downstream(previous, current)


def test_client_setup_vat_change_invalidates_downstream(app_module):
    previous = valid_setup()
    current = {**previous, "default_vat_rate": "13.5%"}

    assert app_module.client_setup_invalidates_downstream(previous, current)


def test_accounting_input_change_is_detected_for_report_invalidation(app_module):
    previous = pd.DataFrame({"Account": ["Office Supplies"], "Amount": [-10.0]})
    changed = previous.copy()
    changed.at[0, "Account"] = "Professional Fees"

    assert app_module.accounting_inputs_changed(previous, changed)
    assert not app_module.accounting_inputs_changed(previous, previous.copy())


def test_description_and_reference_changes_are_report_input_changes(app_module):
    previous = pd.DataFrame(
        {
            "Transaction ID": ["TX000001"],
            "Description": ["Original description"],
            "Reference": ["REF-1"],
        }
    )
    description_changed = previous.copy()
    description_changed.at[0, "Description"] = "Corrected description"
    reference_changed = previous.copy()
    reference_changed.at[0, "Reference"] = "REF-2"

    assert app_module.accounting_inputs_changed(previous, description_changed)
    assert app_module.accounting_inputs_changed(previous, reference_changed)


def test_upload_signature_detects_same_filename_changed_content(app_module):
    assert app_module.upload_content_signature("bank.csv", b"first") != (
        app_module.upload_content_signature("bank.csv", b"second")
    )


def test_failed_replacement_upload_retains_old_file_but_blocks_progress(app_module):
    old_raw = pd.DataFrame({"Date": ["2026-01-01"]})
    session = {
        "client_setup": valid_setup(),
        "uploaded_filename": "bank.csv",
        "uploaded_file_signature": app_module.upload_content_signature("bank.csv", b"A"),
        "raw_data": old_raw,
        "standardised_transactions": pd.DataFrame({"Transaction ID": ["TX000001"]}),
    }

    status, candidate = app_module.stage_uploaded_file(
        session,
        "bank.csv",
        b"B",
        lambda: (_ for _ in ()).throw(ValueError("bad CSV")),
    )

    assert status == "failed"
    assert candidate is None
    assert session["raw_data"] is old_raw
    assert session["uploaded_filename"] == "bank.csv"
    assert session["uploaded_file_signature"] == app_module.upload_content_signature(
        "bank.csv", b"A"
    )
    assert session["upload_failure_signature"] == app_module.upload_content_signature(
        "bank.csv", b"B"
    )
    assert app_module.highest_unlocked_step(session) == app_module.WIZARD_STEP_UPLOAD


def test_reselecting_or_resuming_active_upload_recovers_from_failure(app_module):
    old_raw = pd.DataFrame({"Date": ["2026-01-01"]})
    reports = pd.DataFrame({"Entry No.": [1]})
    session = {
        "client_setup": valid_setup(),
        "uploaded_filename": "file-a.csv",
        "uploaded_file_signature": app_module.upload_content_signature("file-a.csv", b"A"),
        "raw_data": old_raw,
        "standardised_transactions": valid_transactions(app_module),
        "journal_entries": reports,
    }
    status, _ = app_module.stage_uploaded_file(
        session, "file-b.csv", b"B", lambda: (_ for _ in ()).throw(ValueError())
    )
    assert status == "failed"
    assert not app_module.is_step_complete(session, app_module.WIZARD_STEP_UPLOAD)

    status, returned = app_module.stage_uploaded_file(
        session, "file-a.csv", b"A", lambda: (_ for _ in ()).throw(AssertionError())
    )
    assert status == "active"
    assert returned is old_raw
    assert "upload_failure_signature" not in session
    assert app_module.is_step_complete(session, app_module.WIZARD_STEP_UPLOAD)
    assert session["journal_entries"] is reports

    session["upload_failure_signature"] = app_module.upload_content_signature("file-b.csv", b"B")
    status, _ = app_module.stage_uploaded_file(session, None, None, lambda: None)
    assert status == "no_selection"
    assert app_module.resume_active_upload(session)
    assert "upload_failure_signature" not in session
    assert app_module.is_step_complete(session, app_module.WIZARD_STEP_UPLOAD)


def test_valid_replacement_clears_failed_upload_marker(app_module):
    session = {
        "uploaded_filename": "file-a.csv",
        "uploaded_file_signature": app_module.upload_content_signature("file-a.csv", b"A"),
        "raw_data": pd.DataFrame({"Date": ["2026-01-01"]}),
        "upload_failure_signature": app_module.upload_content_signature("file-b.csv", b"B"),
    }
    replacement = pd.DataFrame({"Date": ["2026-02-01"]})

    status, returned = app_module.stage_uploaded_file(
        session, "file-b.csv", b"B", lambda: replacement
    )

    assert status == "replaced"
    assert returned is replacement
    assert session["raw_data"] is replacement
    assert "upload_failure_signature" not in session


def test_currency_change_preserves_reports_but_invalidates_export(app_module):
    transactions = valid_transactions(app_module)
    journal, general_ledger, trial_balance, validation = valid_reports(app_module)
    session = {
        "client_setup": valid_setup(),
        "standardised_transactions": transactions,
        "journal_entries": journal,
        "general_ledger": general_ledger,
        "trial_balance": trial_balance,
        "trial_balance_validation": validation,
        "export_ready": True,
    }
    assert app_module.record_review_completion(session)
    session["wizard_report_snapshot"] = app_module.report_input_snapshot(session)
    session["wizard_report_output_snapshot"] = app_module.report_output_snapshot(session)
    session["wizard_export_snapshot"] = app_module.export_input_snapshot(session)

    app_module.apply_currency_presentation_change(session, "GBP (£)")
    session["client_setup"]["currency"] = "GBP (£)"

    assert session["standardised_transactions"].loc[0, "Currency"] == "GBP (£)"
    assert session["journal_entries"] is journal
    assert session["wizard_report_snapshot"] == app_module.report_input_snapshot(session)
    assert not session["export_ready"]
    assert session["wizard_export_snapshot"] is None


def test_unresolved_work_prepares_draft_without_final_export_marker(app_module):
    session = exportable_session(app_module, account="Suspense")

    payload = app_module.prepare_export_download(session, session["client_setup"])

    assert app_module.current_export_mode(session) == "draft"
    assert payload["mode"] == "draft"
    assert payload["filename"].startswith("DRAFT_lucky_cookie_Acme_Ltd_")
    assert not session.get("export_ready", False)
    assert session.get("wizard_export_snapshot") is None
    assert not app_module.record_final_export_download(session, payload)


def test_final_download_requires_no_unresolved_work_and_records_current_snapshot(app_module):
    session = exportable_session(app_module)
    payload = app_module.prepare_export_download(session, session["client_setup"])

    assert app_module.current_export_mode(session) == "final"
    assert payload["filename"].startswith("FINAL_lucky_cookie_Acme_Ltd_")
    assert app_module.record_final_export_download(session, payload)
    assert app_module.current_export_is_ready(session)

    session["standardised_transactions"].loc[0, "Account"] = "Suspense"
    assert app_module.current_export_mode(session) is None
    assert not app_module.record_final_export_download(session, payload)


def test_prepared_export_payload_is_snapshot_bound_and_navigation_safe(app_module):
    session = exportable_session(app_module)
    first = app_module.prepare_export_download(session, session["client_setup"])
    assert app_module.prepare_export_download(session, session["client_setup"]) is first

    app_module.apply_currency_presentation_change(session, "GBP (£)")
    session["client_setup"]["currency"] = "GBP (£)"
    second = app_module.prepare_export_download(session, session["client_setup"])
    assert second is not None
    assert second is not first
    assert second["snapshot"] != first["snapshot"]

    session["standardised_transactions"].loc[0, "Description"] = "Changed"
    assert app_module.prepare_export_download(session, session["client_setup"]) is None
    assert "prepared_export_payload" not in session

    report_session = exportable_session(app_module)
    app_module.prepare_export_download(report_session, report_session["client_setup"])
    report_session["journal_entries"].loc[0, "Description"] = "Changed report"
    assert app_module.prepare_export_download(
        report_session, report_session["client_setup"]
    ) is None
    assert "prepared_export_payload" not in report_session


def test_saved_mapping_is_preferred_when_revisiting_map_step(app_module):
    options = [app_module.NONE_COLUMN, "Date", "Narrative", "Amount"]
    saved = {"description_column": "Narrative"}

    assert app_module.mapping_choice_index(options, saved, "description_column", "Date") == 2


def test_unchanged_mapping_is_recognized_without_resetting_work(app_module):
    mapping = {"date_column": "Date", "description_column": "Description"}
    transactions = valid_transactions(app_module)
    session = {
        "selected_column_mapping": mapping.copy(),
        "standardised_transactions": transactions,
        "journal_entries": pd.DataFrame({"Entry No.": [1]}),
    }

    assert app_module.mapping_is_already_applied(session, mapping)
    assert session["standardised_transactions"] is transactions
    assert session["journal_entries"] is not None
    assert not app_module.mapping_is_already_applied(
        session, {**mapping, "description_column": "Narrative"}
    )


def test_upload_invalidation_clears_dependent_review_and_reports(app_module, monkeypatch):
    class SessionState(dict):
        __getattr__ = dict.__getitem__
        __setattr__ = dict.__setitem__

    session = SessionState({
        "standardised_transactions": pd.DataFrame({"Transaction ID": ["TX000001"]}),
        "journal_entries": pd.DataFrame({"Entry No.": [1]}),
        "general_ledger": pd.DataFrame({"Account": ["Bank"]}),
        "trial_balance": pd.DataFrame({"Code": ["1000.1"]}),
        "trial_balance_validation": {"balanced": True},
        "manual_vat_transaction_ids": ["TX000001"],
        "ai_classification_proposals": [{"transaction_id": "TX000001"}],
        "ai_classification_client_id": "acme_ltd",
        "ai_classification_generation": 1,
        "wizard_review_complete": True,
        "export_ready": True,
    })
    monkeypatch.setattr(app_module, "st", type("FakeStreamlit", (), {"session_state": session}))

    app_module.clear_mapped_results()

    assert session["standardised_transactions"] is None
    assert session["journal_entries"] is None
    assert session["general_ledger"] is None
    assert session["trial_balance"] is None
    assert session["trial_balance_validation"] is None
    assert session["ai_classification_proposals"] == []
    assert not session["wizard_review_complete"]
    assert not session["export_ready"]

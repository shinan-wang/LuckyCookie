# Lucky Cookie 🥠

**From messy spreadsheets to review-ready finance.**

![Python](https://img.shields.io/badge/python-3.11%E2%80%933.14-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Tests](https://img.shields.io/badge/tests-317%20passed-brightgreen)
![Status](https://img.shields.io/badge/status-Accounting%20Review%20stable-success)

Lucky Cookie is a human-in-the-loop AI financial review agent that transforms
messy financial spreadsheets into accountant-ready working papers. Upload an
inconsistent CSV or Excel file, map and normalize its columns, apply
deterministic rules to known transactions, and ask AI to propose classifications
only for unresolved items. A human reviews and confirms those proposals before
deterministic accounting code generates journals, reports, and Excel outputs.

> **Rules first → AI for ambiguity → human confirmation → deterministic accounting**

Built for OpenAI Build Week 2026 using OpenAI models and Codex. The broader
product direction is a configurable financial workflow engine, while this
release keeps Accounting Review as the stable workflow.

## Contents

- [Feature status](#feature-status)
- [Why Lucky Cookie](#why-lucky-cookie)
- [How it works](#how-it-works)
- [Key features](#key-features)
- [Trust and accounting safeguards](#trust-and-accounting-safeguards)
- [Architecture overview](#architecture-overview)
- [Workflows](#workflows)
- [Quick start](#quick-start)
- [Try the demo](#try-the-demo)
- [Configuration and environment variables](#configuration-and-environment-variables)
- [Local data and privacy](#local-data-and-privacy)
- [Testing and quality checks](#testing-and-quality-checks)
- [Project structure](#project-structure)
- [Current limitations](#current-limitations)
- [Roadmap](#roadmap)
- [License](#license)

## Feature status

### ✅ Accounting Review (Stable)

- Engagement setup
- CSV and Excel file upload
- Reusable column mapping and transaction normalization
- Deterministic rule matching
- AI proposals for unresolved items
- Human review and confirmation before application
- Journal entries, general ledger, trial balance, and reports
- Draft and Final Excel browser downloads
- Client-specific classification memory
- Local telemetry and safe AI fallback behavior

### 🧪 Entity Finance (Experimental, Phase 1)

- Workflow selection
- Configurable Entity types including Trip, Project, Property, Event, and Custom
- Business, profitability, bank-account, opening-balance, currency, FX-method,
  Entity Master, data-quality, and output configuration
- Strict validated persistence
- Downstream Entity Finance steps intentionally locked

Not yet available in Entity Finance:

- Transaction processing
- Entity matching
- Exception queues
- Duplicate detection engine
- FX conversion
- Dashboards
- Final Entity Finance workbook generation

The available FX methods are configuration foundations only:

- Manual Transaction Rate
- Manual Period Rate
- No Consolidated Conversion

These FX methods do not yet perform conversion. There is no live FX provider or completed conversion engine.

## 🎯 Why Lucky Cookie

Financial review often begins with client spreadsheets that use inconsistent
headers, layouts, and formats. Classification rules vary by client, unclear
transactions require professional judgment, and spreadsheets remain a common
delivery format. Fully autonomous AI is not a safe basis for financial posting.

Lucky Cookie uses a deliberately bounded workflow:

**Rules first → AI for ambiguity → human confirmation → deterministic accounting**

It is designed for accountants, bookkeepers, freelance finance professionals,
and small finance teams handling inconsistent client files. Entity Finance is a
foundation for future operational-finance workflows involving Trips, Projects,
Properties, Events, or other configurable business entities.

## ⚙️ How it works

The stable Accounting Review workflow is:

```text
Setup → Upload → Map → Review & Categorise → Journal & Reports → Export
```

1. **Setup:** define the client, reporting period, jurisdiction, currency, and
   VAT settings.
2. **Upload:** provide a CSV or Excel transaction file.
3. **Map:** map source columns into Lucky Cookie's normalized transaction
   schema and apply deterministic mapping rules.
4. **Review & Categorise:** review transactions manually and, when configured,
   request structured AI proposals for unresolved items.
5. **Journal & Reports:** generate deterministic journal entries, a general
   ledger, trial balance, and report previews.
6. **Export:** download a Draft workbook while unresolved items remain, or a
   Final workbook when the reviewed reports satisfy the final-export checks.

The experimental target workflow is:

```text
Setup → Upload → Map → Match & Categorise → Review Exceptions
      → Dashboard & Reports → Download Workbook
```

Only Entity Finance **Setup** is implemented in Phase 1. Every later Entity
Finance step is currently locked.

## ✨ Key features

- Reusable column mapping for inconsistent client spreadsheets
- Normalization of transaction dates, descriptions, amounts, and related fields
- VAT-aware review for the supported Accounting Review workflow
- Deterministic global, client-memory, and keyword classification rules
- Structured AI review for unresolved transactions
- Strict validation of model responses against allowed accounting choices
- Human approval before any AI proposal is applied
- Client-specific classification memory in the local mapping library
- Proposal freshness and input-snapshot protection
- Safe manual-review fallback when AI is unavailable or invalid
- Distinct Draft and Final export states
- In-memory Excel working-paper generation for browser downloads
- Best-effort, local telemetry that does not store API keys or transaction content
- Versioned, validated engagement persistence
- A validated Entity Finance configuration foundation

## 🛡️ Trust and accounting safeguards

- **AI proposes; humans approve.** AI suggestions cannot directly post accounting
  entries or silently mutate transaction data.
- Journal, ledger, trial-balance, VAT, and report calculations remain in
  deterministic application code.
- Structured model output is validated before it can become a proposal.
- Invalid or stale proposals fail closed, including when transaction or chart
  context changes.
- Missing or failed AI access leaves transactions available for manual review.
- Engagement and Entity Finance configuration is validated before persistence.
- Mixed currencies are not presented as consolidated totals without an explicit
  conversion method. **No Consolidated Conversion** keeps currencies separate.

Lucky Cookie supports professional review; it does not replace professional
judgment or guarantee accounting or regulatory compliance.

<!--
## Screenshots and demo

Demo video and screenshots will be added under docs/assets/ before final submission.

Recommended assets:
- docs/assets/demo.gif
- docs/assets/setup.png
- docs/assets/mapping.png
- docs/assets/ai-review.png
- docs/assets/reports.png
- docs/assets/export.png
- docs/assets/entity-finance-setup.png
-->

## 🏗️ Architecture overview

```text
Input files
  → normalization and validation
  → deterministic rules
  → unresolved transaction queue
  → OpenAI structured proposal
  → human confirmation
  → deterministic accounting engine
  → reports and Excel export
```

The Streamlit interface coordinates focused Python modules for mapping,
engagement persistence, AI proposal validation, telemetry, trial-balance data,
and workflow configuration. Entity Finance reuses the shared transaction and
validation foundation but currently provides Setup and configuration only.

## Workflows

### Accounting Review

Accounting Review is the release-ready path for turning uploaded transactions
into reviewed working papers. It combines reusable mappings and deterministic
rules with optional AI assistance, explicit human confirmation, deterministic
accounting outputs, and snapshot-bound Draft or Final downloads.

### Entity Finance

Entity Finance is an Experimental / Phase 1 configuration foundation for work
organized around configurable Entities. Setup can be validated, saved, and
reloaded. Transaction processing, matching, conversion, dashboards, and workbook
generation are not active in this workflow, and its downstream steps remain
locked.

## 🚀 Quick start

### Prerequisites

- Python 3.11–3.14
- `git`
- An OpenAI API key is optional. It is only needed for AI-assisted review;
  manual review and deterministic accounting work without it.

### Install and run

```bash
git clone https://github.com/shinan-wang/LuckyCookie.git
cd LuckyCookie
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

For development and quality checks, install the additional requirements:

```bash
pip install -r requirements-dev.txt
```

On Windows PowerShell, activate the environment with:

```powershell
.venv\Scripts\Activate.ps1
```

No Docker configuration is included in this release.

## Try the demo

Use the synthetic EUR sample ledger included in this repository:

`samples/LuckyCookie_Demo_Ledger.xlsx`

The sample is designed for the Lucky Cookie import and review workflow. It
contains only synthetic data and uses a single EUR currency. Mixed-currency
uploads are intentionally blocked in the current MVP to prevent incompatible
amounts from being silently combined.

## 🔐 Configuration and environment variables

AI review is optional. Manual review and deterministic accounting workflows work
without an OpenAI API key; unresolved items remain available for human review.

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | Enables user-triggered OpenAI classification. It may also be supplied as `OPENAI_API_KEY` in ignored Streamlit secrets. |
| `OPENAI_MODEL` | Overrides the configured model. The current repository default is `gpt-5.6`. |
| `LUCKY_COOKIE_DEV_MODE` | Set to `true` to expose local AI-failure simulations for resilience testing. |
| `LUCKY_COOKIE_INPUT_COST_PER_1K` | Optional local input-token cost rate used for telemetry estimates. |
| `LUCKY_COOKIE_OUTPUT_COST_PER_1K` | Optional local output-token cost rate used for telemetry estimates. |

For example:

```bash
export OPENAI_API_KEY="your-key"
export OPENAI_MODEL="gpt-5.6"  # optional; this is already the current default
streamlit run app.py
```

Never commit API keys or other credentials. Use environment variables or the
gitignored `.streamlit/secrets.toml` file for local secrets.

## 🗂️ Local data and privacy

- Saved engagements are stored under `database/engagements/`.
- The writable client mapping library is `database/mapping_library.xlsx`; the
  tracked read-only seed is `templates/default_mapping_library.xlsx`.
- AI run telemetry is appended locally under `database/telemetry/<client_id>.jsonl`.
  It records validated counts, status, model and token metadata, timing, and an
  optional cost estimate. It does not record API keys or transaction content.
- Runtime content under `database/`, `uploads/`, `exports/excel/`, and
  `exports/pdf/` is gitignored while directory placeholders remain tracked.
- Uploaded financial data and generated working papers should not be committed.
- When a user invokes AI review, the unresolved transaction data and relevant
  classification context may be sent to the configured OpenAI API. Requests are
  configured with API storage disabled by the application.

Lucky Cookie is a local Streamlit application, but it is not completely offline
when OpenAI review is used.

## ✅ Testing and quality checks

Install `requirements-dev.txt`, then run:

```bash
pytest -q
ruff check .
.venv/bin/mypy modules
```

At the release-candidate review:

- The full suite passed: **317 tests passed**.
- Ruff passed.
- Production modules passed the scoped mypy check.
- Full-project mypy still has known legacy debt in `app.py` and tests; this
  release does not claim that all mypy checks pass.

## 🧱 Project structure

```text
LuckyCookie/
├── app.py                         # Streamlit application and workflow UI
├── modules/                       # Validation, mapping, AI, persistence, and workflow logic
│   ├── ai_review.py
│   ├── ai_telemetry.py
│   ├── engagement.py
│   ├── entity_finance_models.py
│   ├── entity_finance_validation.py
│   ├── mapping.py
│   ├── openai_service.py
│   ├── trial_balance.py
│   └── workflow_config.py
├── templates/                     # Tracked mapping and trial-balance reference workbooks
├── tests/                         # Unit, integration, persistence, and workflow regression tests
├── docs/                          # Manual resilience test documentation
├── database/                      # Gitignored local persistence and telemetry
├── uploads/                       # Sample input plus gitignored local uploads
├── exports/                       # Gitignored local export directories
├── requirements.txt               # Runtime dependencies and supported Python range
├── requirements-dev.txt           # Test, lint, and type-check dependencies
└── LICENSE                        # MIT License
```

## ⚠️ Current limitations

- Lucky Cookie runs as a local Streamlit application.
- There is no direct Xero, QuickBooks, or other accounting-platform integration.
- There are no live bank feeds.
- OCR and invoice ingestion are not included.
- Real AI review requires configured API access. Dev Mode only simulates failure
  paths for resilience testing; manual review remains available without AI.
- Accounting Review is the stable workflow. Entity Finance is experimental and
  setup-only.
- Full-project mypy debt remains in `app.py` and tests.
- Outputs require professional review and judgment before use.

## 🛣️ Roadmap

- Improve Accounting Review onboarding and demo experience
- Entity Finance transaction normalization and mapping
- Manual Entity assignment and a missing-Entity queue
- Duplicate review
- A safe manual FX conversion workflow
- Entity profitability dashboards
- Protected client workbook generation
- Optional AI-assisted business discovery
- Accounting-platform integrations

These are development directions, not completed features or dated commitments.

## 📄 License

Licensed under the MIT License. See `LICENSE` for details.

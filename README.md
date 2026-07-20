# Lucky Cookie

Personal AI bookkeeping application for automating bookkeeping, reconciliation, financial reporting, and audit work.

**Not a SaaS product** — runs locally on your MacBook via Streamlit.

## Tech Stack

- Python 3.13
- Streamlit
- Pandas
- OpenPyXL
- XlsxWriter

## Project Structure

```
LuckyCookie/
├── app.py                  # Streamlit entry point
├── modules/                # Core bookkeeping logic
├── templates/              # Excel templates (COA, financial statements)
├── uploads/                # Incoming client files
├── exports/                # Generated reports
│   ├── excel/
│   └── pdf/
├── database/               # Local data storage
└── assets/                 # Static assets (images, fonts, etc.)
```

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

## Optional AI classification

AI classification is user-triggered and processes unresolved or Suspense
transactions only. Set the API key in your shell before starting Streamlit:

```bash
export OPENAI_API_KEY="your-key"
```

You can optionally set `OPENAI_MODEL`; the default is `gpt-5.6`. API keys and
pending AI proposals are never written to engagement files. AI output remains a
proposal until a human confirms the account, transaction type, and VAT rate.
VAT amounts, journals, ledgers, and trial balances continue to be calculated by
deterministic application code.

The tracked `templates/default_mapping_library.xlsx` file is a read-only seed.
On first mapping use, Lucky Cookie creates the ignored runtime workbook at
`database/mapping_library.xlsx`; human-confirmed client memory is stored there
using the existing Client Mapping worksheet schema.

## Feature status

Stable:

- Accounting Review workflow
- Upload and mapping
- Review and categorisation
- AI proposals with human confirmation
- Deterministic journals and reports
- Draft and Final Excel browser downloads

Experimental / Phase 1:

- Entity Finance Setup and configuration foundation

Not yet available in Entity Finance:

- Transaction processing
- Entity matching
- Exception queues
- Duplicate detection
- FX conversion
- Dashboards
- Final workbook generation

The three Entity Finance FX methods are configuration foundations only. They
do not yet perform conversion or permit combined cross-currency reporting.

## License

Licensed under the MIT License. See `LICENSE` for details.

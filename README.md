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

## License

Private — personal use only.

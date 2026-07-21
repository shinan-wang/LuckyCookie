# Manual AI-unavailable resilience test

Run this check before a release when changing Streamlit or the AI transport boundary.

1. In a fresh terminal, unset `OPENAI_API_KEY` and start the app with `streamlit run app.py`.
2. Complete Client Setup and upload `uploads/sample_transactions_ireland.csv` (or another safe demo CSV).
3. Continue to Review & Categorise Transactions and select **Classify unresolved with AI**.
4. Confirm the app stays running and shows: “AI classification is currently unavailable. Your transactions have not been changed and remain ready for manual review.”
5. Confirm unresolved rows are still visible for manual review, with no new AI proposal applied.
6. Confirm the transaction VAT Amount values are unchanged from immediately before the attempt.
7. Confirm Journal Entries, General Ledger, and Trial Balance session outputs are unchanged (or remain absent if not previously generated).
8. Check `database/telemetry/<client-id>.jsonl` for one new record with a fallback status and `missing_api_key`; it must contain no API key, description, prompt, or raw model response.

Optional development checks: start with `LUCKY_COOKIE_DEV_MODE=true` and use each listed simulation in the Development-only AI failure simulation panel. Repeat steps 3–7 for every simulation.

"""Fail-closed validation helpers for uploaded transaction data."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
import re
from typing import Any

import pandas as pd


SUPPORTED_UPLOAD_CURRENCIES = frozenset(
    {
        "EUR",
        "USD",
        "GBP",
        "CAD",
        "AUD",
        "CHF",
        "JPY",
        "CNY",
        "HKD",
        "SGD",
        "NZD",
        "SEK",
        "NOK",
        "DKK",
    }
)
CURRENCY_COLUMN_THRESHOLD = 0.8


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return str(value).strip() == ""


@dataclass(frozen=True)
class CurrencyColumnResult:
    """A raw column whose non-blank values are predominantly currency codes."""

    column: str
    recognised_codes: tuple[str, ...]
    recognised_ratio: float


@dataclass(frozen=True)
class MixedCurrencyResult:
    """Persistable engagement-level result from the upload currency scan."""

    detected_column: str | None
    recognised_codes: tuple[str, ...]
    is_blocking: bool
    error_message: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def detect_currency_columns(raw_data: pd.DataFrame) -> list[CurrencyColumnResult]:
    """Return columns where at least 80% of non-blank values are ISO codes."""
    results: list[CurrencyColumnResult] = []
    for column in raw_data.columns:
        values = [
            str(value).strip().upper()
            for value in raw_data[column].tolist()
            if not _is_blank(value)
        ]
        if not values:
            continue
        recognised = [value for value in values if value in SUPPORTED_UPLOAD_CURRENCIES]
        ratio = len(recognised) / len(values)
        if ratio >= CURRENCY_COLUMN_THRESHOLD:
            results.append(
                CurrencyColumnResult(
                    column=str(column),
                    recognised_codes=tuple(sorted(set(recognised))),
                    recognised_ratio=ratio,
                )
            )
    return results


def detect_mixed_currency_upload(raw_data: pd.DataFrame) -> MixedCurrencyResult:
    """Return a blocking result when a currency-like column has multiple codes."""
    currency_columns = detect_currency_columns(raw_data)
    for result in currency_columns:
        if len(result.recognised_codes) > 1:
            codes = ", ".join(result.recognised_codes)
            return MixedCurrencyResult(
                detected_column=result.column,
                recognised_codes=result.recognised_codes,
                is_blocking=True,
                error_message=(
                    f"This upload contains multiple currencies ({codes}). "
                    "Multi-currency accounting is not yet supported. Please split "
                    "the file into one upload per currency."
                ),
            )
    first = currency_columns[0] if currency_columns else None
    return MixedCurrencyResult(
        detected_column=first.column if first else None,
        recognised_codes=first.recognised_codes if first else (),
        is_blocking=False,
        error_message=None,
    )


_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T\s].*)?$")
_SEPARATED_DATE_RE = re.compile(
    r"^(?P<first>\d{1,2})(?P<separator>[/.])(?P<second>\d{1,2})"
    r"(?P=separator)(?P<year>\d{4})(?:[T\s].*)?$"
)


def infer_date_column_format(series: pd.Series) -> str:
    """Infer one interpretation for all slash/dot dates in an upload column."""
    separated: list[tuple[int, int]] = []
    for value in series.tolist():
        if _is_blank(value) or isinstance(value, (date, datetime, pd.Timestamp)):
            continue
        match = _SEPARATED_DATE_RE.fullmatch(str(value).strip())
        if match:
            separated.append((int(match.group("first")), int(match.group("second"))))
    if any(first > 12 for first, _ in separated):
        return "dayfirst"
    if any(second > 12 for _, second in separated):
        return "monthfirst"
    return "dayfirst"


def parse_date_column(series: pd.Series) -> pd.Series:
    """Parse a date column consistently, preserving invalid values as NaT."""
    interpretation = infer_date_column_format(series)
    dayfirst = interpretation == "dayfirst"
    parsed_values: list[Any] = []

    def normalize_timestamp(value: Any) -> pd.Timestamp | Any:
        parsed = pd.to_datetime(value, errors="coerce", utc=True)
        if isinstance(parsed, pd.Timestamp) and parsed.tzinfo is not None:
            return parsed.tz_convert(None)
        return parsed

    for value in series.tolist():
        if _is_blank(value):
            parsed_values.append(pd.NaT)
            continue
        if isinstance(value, (date, datetime, pd.Timestamp)):
            parsed_values.append(normalize_timestamp(value))
            continue
        text = str(value).strip()
        if _ISO_DATE_RE.fullmatch(text):
            parsed_values.append(normalize_timestamp(text))
            continue
        match = _SEPARATED_DATE_RE.fullmatch(text)
        if not match:
            parsed_values.append(pd.NaT)
            continue
        separator = re.escape(match.group("separator"))
        if dayfirst:
            pattern = rf"^(\d{{1,2}}){separator}(\d{{1,2}}){separator}(\d{{4}})"
            replacement = r"\3-\2-\1"
        else:
            pattern = rf"^(\d{{1,2}}){separator}(\d{{1,2}}){separator}(\d{{4}})"
            replacement = r"\3-\1-\2"
        iso_text = re.sub(pattern, replacement, text)
        parsed_values.append(normalize_timestamp(iso_text))
    return pd.Series(parsed_values, index=series.index, dtype="datetime64[ns]")

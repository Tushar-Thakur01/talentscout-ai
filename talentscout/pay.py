"""Establish pay periods from source metadata or matching advertised amounts."""

import re

PERIODS = {
    "hour": "hour",
    "hr": "hour",
    "day": "day",
    "week": "week",
    "wk": "week",
    "month": "month",
    "year": "year",
    "yr": "year",
    "annum": "year",
    "annual": "year",
    "hourly": "hour",
    "daily": "day",
    "weekly": "week",
    "monthly": "month",
    "yearly": "year",
    "annually": "year",
}
RATE = re.compile(
    r"(?<![\d.])([\d][\d,]*(?:\.\d+)?)([kK]?)\s*(?:(?:/|per\s+|an?\s+)(hour|hr|day|week|wk|month|year|yr|annum)|\s+(hourly|daily|weekly|monthly|yearly|annually))\b",
    re.IGNORECASE,
)


def known_period(row, description, low, high):
    explicit = str(row.get("salary_period") or "").lower()
    if explicit in PERIODS:
        return PERIODS[explicit]
    matches = set()
    for amount, scale, unit, adverb in RATE.findall(description):
        value = float(amount.replace(",", "")) * (1000 if scale else 1)
        if value in {low, high}:
            matches.add(PERIODS[(unit or adverb).lower()])
    return matches.pop() if len(matches) == 1 else None

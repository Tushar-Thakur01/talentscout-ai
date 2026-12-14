from datetime import UTC, datetime

import pytest

from talentscout.graph import duplicate_keys, inputs
from talentscout.jobs import normalize, safe_url
from talentscout.models import Search
from talentscout.report import annual, confidence, quantile


@pytest.mark.parametrize(
    "period,factor", [("hour", 2080), ("day", 260), ("week", 52), ("month", 12), ("year", 1)]
)
def test_periods(period, factor):
    r = {"low": 10, "high": 20, "predicted": False, "currency": "USD", "period": period}
    assert annual(r, "USD") == 15 * factor


@pytest.mark.parametrize(
    "changes",
    [
        {"predicted": True},
        {"predicted": None},
        {"currency": "INR"},
        {"low": 25},
        {"low": -1},
        {"period": None},
        {"low": None, "high": None},
    ],
)
def test_unusable_salary(changes):
    assert (
        annual(
            {"low": 10, "high": 20, "currency": "USD", "predicted": False, "period": "year"}
            | changes,
            "USD",
        )
        is None
    )


def test_percentiles():
    assert [quantile([8, 2, 4, 6], p) for p in (0.25, 0.5, 0.75)] == [3.5, 5, 6.5]
    assert quantile([], 0.5) is None


@pytest.mark.parametrize(
    "count,n,coverage,degraded,label",
    [
        (10, 50, 0.8, False, "High"),
        (10, 50, 0.8, True, "Medium"),
        (5, 20, 0.5, False, "Medium"),
        (4, 20, 1, False, "Low"),
        (5, 19, 1, False, "Low"),
        (10, 50, 0.49, False, "Low"),
    ],
)
def test_confidence(count, n, coverage, degraded, label):
    assert confidence(count, n, coverage, degraded) == label


def test_missing_fields_and_injection_url():
    p = normalize(
        {
            "title": "Developer",
            "redirect_url": "javascript:alert(1)",
            "salary_min": "nan",
            "created": "garbage",
        },
        "us",
        datetime.now(UTC),
    )
    assert p.url is p.published is p.employer is p.predicted is p.low is None
    assert normalize({}, "us", datetime.now(UTC)) is None
    assert safe_url("https://example.com/job/1#tracking") == "https://example.com/job/1"
    assert (
        safe_url("https://example.com/job/1?id=123&utm_source=developer-id&app_key=secret")
        == "https://example.com/job/1?id=123"
    )


def test_dedup_keys():
    p = normalize(
        {"title": "Engineer", "id": "1", "redirect_url": "https://example.com/a"},
        "us",
        datetime.now(UTC),
    ).model_dump()
    assert set(duplicate_keys(p)) & set(duplicate_keys(p | {"id": "alternate"}))
    assert not set(duplicate_keys(p)) & set(duplicate_keys(p | {"id": "2", "url": None}))


@pytest.mark.parametrize(
    "args", [{"country": "xx"}, {"page": 11}, {"max_days_old": 0}, {"results_per_page": 51}]
)
def test_search_validation(args):
    with pytest.raises(ValueError):
        Search.model_validate({"country": "gb", "query": "Engineer", "location": "London"} | args)


@pytest.mark.parametrize("request_text", ["", " " * 2, "a" * 2001])
def test_request_validation(request_text):
    with pytest.raises(ValueError):
        inputs(request_text)

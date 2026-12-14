import hashlib
import logging
import os
import random
import time
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from langchain_core.tools import tool
from pydantic import ValidationError

from .models import CURRENCIES, LiveCredentials, Posting, Search
from .pay import known_period


class _ProtectSearchCredentials(logging.Filter):
    """HTTPX logs the full request URL at INFO, including query-string credentials."""

    def filter(self, record):
        message = record.getMessage()
        if "api.adzuna.com" in message and ("app_key=" in message or "app_id=" in message):
            record.msg = "Adzuna API request (credential-bearing URL omitted)"
            record.args = ()
        return True


logging.getLogger("httpx").addFilter(_ProtectSearchCredentials())


class ProviderError(Exception):
    """Safe public message without credential-bearing URLs."""


def safe_url(value):
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value or "")
        if (
            url.scheme in ("http", "https")
            and url.hostname
            and not url.username
            and not url.password
        ):
            # Adzuna can embed the developer's application ID in a tracking parameter.
            params = parse_qsl(url.query, keep_blank_values=True)
            public = [
                (key, val)
                for key, val in params
                if not key.lower().startswith("utm_")
                and key.lower() not in {"app_id", "app_key", "api_key", "appid", "appkey", "apikey"}
            ]
            query = urlencode(public) if len(public) != len(params) else url.query
            return urlunsplit((url.scheme, url.netloc, url.path, query, ""))
    except ValueError:
        pass
    return None


def canonical_url(value):
    url = urlsplit(value)
    params = [
        (k, v)
        for k, v in parse_qsl(url.query, keep_blank_values=True)
        if not k.lower().startswith("utm_")
    ]
    return urlunsplit(
        (url.scheme.lower(), url.netloc.lower(), url.path, urlencode(sorted(params)), "")
    )


def number(value):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
        return n if 0 < n < 1e10 else None
    except (TypeError, ValueError):
        return None


def normalize(row: dict, country: str, now: datetime) -> Posting | None:
    if (
        not isinstance(row, dict)
        or not isinstance(row.get("title"), str)
        or not row["title"].strip()
    ):
        return None

    def name(key):
        obj = row.get(key)
        value = obj.get("display_name") if isinstance(obj, dict) else None
        return value.strip() or None if isinstance(value, str) else None

    url = safe_url(row.get("redirect_url"))
    title = row["title"].strip()
    description = row.get("description")
    description = description[:8000] if isinstance(description, str) else ""
    employer, location = name("company"), name("location")
    low, high = number(row.get("salary_min")), number(row.get("salary_max"))
    seed = (title, employer, location, row.get("created"), description, low, high)
    provider_id = row.get("id")
    if type(provider_id) not in (str, int) or not str(provider_id).strip():
        provider_id = None
    identity = (
        provider_id
        if provider_id is not None
        else hashlib.sha256(str(url or seed).encode()).hexdigest()[:24]
    )
    created = row.get("created")
    published = None
    try:
        if isinstance(created, str):
            parsed = datetime.fromisoformat(created)
            if parsed.tzinfo:
                published = parsed.astimezone(UTC)
    except (ValueError, OverflowError):
        pass
    flag = str(row.get("salary_is_predicted")).lower()
    employment = row.get("contract_type")
    try:
        return Posting(
            id=f"adzuna-{country}-{identity}",
            inferred_id=provider_id is None,
            title=title,
            source="Adzuna",
            employer=employer,
            location=location,
            description=description,
            url=url,
            published=published,
            retrieved=now,
            low=low,
            high=high,
            period=known_period(row, description, low, high),
            currency=CURRENCIES[country],
            predicted={"0": False, "false": False, "1": True, "true": True}.get(flag),
            employment=employment if isinstance(employment, str) else None,
        )
    except ValidationError:
        return None


def retry_delay(response, attempt):
    header = response.headers.get("Retry-After", "") if response is not None else ""
    try:
        delay = float(header)
    except ValueError:
        try:
            delay = (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds()
        except (TypeError, ValueError):
            delay = 2**attempt + random.random()
    if delay > 15:
        raise ProviderError("Provider requested a longer cooldown. Retry later.")
    return max(0, delay)


def fetch(args, client, retries=2, credentials: LiveCredentials | None = None):
    if credentials is None:
        auth = {"app_id": os.getenv("ADZUNA_APP_ID"), "app_key": os.getenv("ADZUNA_APP_KEY")}
    else:
        auth = {
            "app_id": credentials.adzuna_app_id.get_secret_value(),
            "app_key": credentials.adzuna_app_key.get_secret_value(),
        }
    if not all(auth.values()):
        raise ProviderError("Set ADZUNA_APP_ID and ADZUNA_APP_KEY for live searches.")
    path = f"https://api.adzuna.com/v1/api/jobs/{args.country}/search/{args.page}"
    params = dict(
        **auth,
        what=args.query,
        where=args.location,
        results_per_page=args.results_per_page,
        max_days_old=args.max_days_old,
    )
    for selected_filter in (args.schedule, args.contract):
        if selected_filter is not None:
            params[selected_filter] = 1
    for attempt in range(retries + 1):
        response = None
        try:
            response = client.get(path, params=params, headers={"Accept": "application/json"})
            if response.status_code == 200:
                data = response.json()
                if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                    raise ProviderError("Unexpected jobs response structure.")
                return data
            if response.status_code != 429 and response.status_code < 500:
                raise ProviderError(f"Jobs API rejected the request (HTTP {response.status_code}).")
        except httpx.TransportError:
            pass
        except ValueError:
            raise ProviderError("Unreadable jobs response.") from None
        if attempt < retries:
            time.sleep(retry_delay(response, attempt))
    raise ProviderError("Jobs service unavailable or rate limited. Retry later.")


def fixture(args, now, size):
    rows = []
    for i in range(
        (args.page - 1) * args.results_per_page, min(args.page * args.results_per_page, size)
    ):
        role = args.query
        skill = ("SQL and Postgres", "Python and SQL", "JavaScript and React.js")[i % 3]
        rows.append(
            Posting(
                id=f"fixture-{i:03}",
                title=role,
                source="Synthetic fixture",
                location=args.location,
                employer=f"Fixture employer {i % 9 + 1}",
                description=f"Required: {skill}.",
                retrieved=now,
                published=now - timedelta(days=i % args.max_days_old),
                currency=CURRENCIES[args.country],
                period="year",
                low=50000 + i * 100 if i % 4 else None,
                high=65000 + i * 100 if i % 4 else None,
                predicted=i % 7 == 0,
            )
        )
    return rows


def jobs_tool(demo, now, size=60, transport=None, credentials: LiveCredentials | None = None):
    @tool("search_jobs", args_schema=Search)
    def search_jobs(**kwargs):
        """Retrieve one page of jobs within the approved geographic scope."""
        args = Search(**kwargs)
        if demo:
            rows = fixture(args, now, size)
            raw = len(rows)
            total = size
        else:
            with httpx.Client(
                timeout=float(os.getenv("REQUEST_TIMEOUT_SECONDS", "20")),
                transport=transport,
                follow_redirects=False,
            ) as client:
                retries = max(0, min(2, int(os.getenv("MAX_HTTP_RETRIES", "2"))))
                if credentials is not None:
                    retries = 0
                data = fetch(args, client, retries=retries, credentials=credentials)
            raw = len(data["results"])
            rows = [p for row in data["results"] if (p := normalize(row, args.country, now))]
            total = data.get("count")
        return {"rows": [p.model_dump(mode="json") for p in rows], "raw": raw, "total": total}

    return search_jobs

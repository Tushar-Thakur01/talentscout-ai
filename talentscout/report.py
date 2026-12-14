import math
import os
from collections import Counter, defaultdict
from datetime import UTC, datetime

from .jobs import ProviderError
from .models import CURRENCIES, Editorial, Insight, MarketBrief

ALIASES = {
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "react.js": "React",
    "react": "React",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "amazon web services": "AWS",
    "aws": "AWS",
    "google cloud platform": "GCP",
    "gcp": "GCP",
    "sql": "SQL",
    "python": "Python",
}


def quantile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    point = (len(ordered) - 1) * p
    lo = math.floor(point)
    return round(ordered[lo] + (ordered[math.ceil(point)] - ordered[lo]) * (point - lo), 2)


def annual(row: dict, currency: str) -> float | None:
    values = [v for v in (row["low"], row["high"]) if v is not None]
    if (
        row["predicted"] is not False
        or not values
        or min(values) <= 0
        or values[-1] < values[0]
        or row["currency"] != currency
    ):
        return None
    factor = {
        "year": 1,
        "month": 12,
        "week": 52,
        "day": 52 * float(os.getenv("DAYS_PER_WEEK", "5")),
        "hour": 52 * float(os.getenv("HOURS_PER_WEEK", "40")),
    }.get(row["period"])
    return (sum(values) / len(values)) * factor if factor else None


def confidence(count, n, coverage, degraded=False):
    if (
        n >= int(os.getenv("HIGH_SAMPLE", "50"))
        and count >= int(os.getenv("HIGH_SUPPORT", "10"))
        and coverage >= 0.8
        and not degraded
    ):
        return "High"
    if (
        n >= int(os.getenv("MEDIUM_SAMPLE", "20"))
        and count >= int(os.getenv("MEDIUM_SUPPORT", "5"))
        and coverage >= 0.5
    ):
        return "Medium"
    return "Low"


def make_brief(s, model):
    plan = s["plan"]
    currency = (
        s["prefs"].get("currency") or plan.get("reporting_currency") or CURRENCIES[plan["country"]]
    )
    evidence = {}
    skills = defaultdict(list)
    employers = defaultdict(list)
    dates = {}
    salaries = {}
    disclosed = []
    now = datetime.fromisoformat(s["now"])
    for key, r in sorted(s["rows"].items()):
        f = s["findings"].get(key)
        if not f or not f["relevant"]:
            continue
        names = set()
        for name in f["required"] + f["preferred"]:
            canonical = ALIASES.get(name.casefold(), name.strip().casefold())
            if canonical:
                names.add(canonical)
        for name in sorted(names):
            skills[name].append(key)
        if r["employer"]:
            employers[r["employer"]].append(key)
        if r["published"]:
            dates[key] = (
                now.date() - datetime.fromisoformat(r["published"]).astimezone(UTC).date()
            ).days
        if r["predicted"] is False and any(r[k] is not None for k in ("low", "high")):
            disclosed.append(key)
        value = annual(r, currency)
        if value is not None:
            salaries[key] = value
        evidence[key] = {k: v for k, v in r.items() if k != "description"} | {
            "skills": sorted(names),
            "annual_midpoint": value,
            "required": f["required"],
            "preferred": f["preferred"],
            "seniority": f.get("seniority"),
            "compensation_quote": f.get("compensation_quote"),
        }
    n = len(evidence)
    warnings = list(s["warnings"])
    if model.used_fallback:
        warnings.append(
            "Gemini quota exhausted. Continued with explicitly configured local Ollama."
        )
    failed = sorted(s["rows"].keys() - s["findings"].keys())
    if failed:
        warnings.append(f"{len(failed)} postings lack a valid extraction and were excluded.")
    if n < min(plan["target"], s["minimum"]):
        warnings.append("Sample remained below the requested minimum.")
    degraded = bool(warnings or s["retry"])
    coverage = len(s["findings"]) / max(1, len(s["rows"]))

    def insight(cat, msg, ids, completeness=1, caveat="Sampled postings only."):
        return Insight(
            category=cat,
            finding=msg,
            confidence=confidence(len(ids), n, min(coverage, completeness), degraded),
            support=len(ids),
            denominator=n,
            ids=sorted(ids),
            caveat=caveat,
        )

    top_skills = [
        insight("Skills", name, ids)
        for name, ids in sorted(skills.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:12]
    ]
    titles = [plan["title"]] + [
        v for v in plan["variants"] if v in {e["title"] for e in evidence.values()}
    ]
    try:
        edit = model.structured(
            Editorial, {"titles": titles, "skills": [i.finding for i in top_skills[:5]]}
        )
        if (
            edit.suggested_title not in titles
            or edit.lead_skill
            and edit.lead_skill not in [i.finding for i in top_skills[:5]]
        ):
            raise ProviderError("Editorial output failed evidence validation.")
    except ProviderError as exc:
        warnings.append(str(exc))
        edit = Editorial(suggested_title=titles[0])
    values = list(salaries.values())
    q1, median, q3 = [quantile(values, p) for p in (0.25, 0.5, 0.75)]
    band = [q1, q3] if len(values) >= 3 else None
    recency = {str(d): sum(0 <= v < d for v in dates.values()) for d in (7, 14, 30)}
    top = dict(Counter({k: len(v) for k, v in employers.items()}).most_common(10))
    insights = [
        insight(
            "Demand",
            f"{n} relevant postings across {len(employers)} identified employers.",
            list(evidence),
            sum(map(len, employers.values())) / max(1, n),
        ),
        insight(
            "Compensation",
            f"Median annual midpoint: {currency} {median:,.2f}."
            if median is not None
            else "No comparable annual salary observations.",
            list(salaries),
            len(values) / max(1, n),
            "Excludes predicted, unknown-origin and incompatible pay.",
        ),
    ]
    recency_ids = [key for key, age in dates.items() if 0 <= age < 7]
    insights.append(
        insight(
            "Recency",
            f"{len(recency_ids)} sampled postings were published in the last seven days.",
            recency_ids,
            len(dates) / max(1, n),
        )
    )
    if top:
        leader = next(iter(top))
        insights.append(
            insight("Employers", f"{leader} supplied the most sampled postings.", employers[leader])
        )
    recent = recency["7"]
    outlook = "Competitive"
    reason = "Thin demand evidence. Actual hiring difficulty cannot be established."
    if n >= 20 and coverage >= 0.5:
        if len(employers) >= 8 and recent / n >= 0.5 and max(top.values(), default=0) / n < 0.35:
            outlook, reason = (
                "Hard to fill",
                "Many distinct employers have recently advertised comparable roles.",
            )
        elif (
            len(employers) <= 3
            and len(dates) >= n * 0.8
            and recent / n < 0.25
            and sum(map(len, employers.values())) >= n * 0.8
        ):
            outlook, reason = (
                "Favourable",
                "Observed demand is concentrated and relatively few sampled ads are recent.",
            )
        else:
            reason = "The sample shows active demand without a strong directional signal."
    source = (
        "Demo mode — synthetic fixture data, not live market evidence." if s["demo"] else "Adzuna"
    )
    summary = f"The search identified {n} relevant postings for {plan['title']} in {plan['location']}. Comparable annual pay was available for {len(values)} postings."
    rank = [i.finding for i in top_skills[:5]]
    if edit.lead_skill in rank:
        rank.remove(edit.lead_skill)
        rank.insert(0, edit.lead_skill)
    notes = {
        "errors": [h["error"] for h in s["history"] if "error" in h],
        "scope": plan["location"],
        "source": source,
        "source_url": None if s["demo"] else "https://www.adzuna.co.uk",
        "retrieved": s["now"],
        "clarification": s["answers"],
        "plan": plan,
        "searches": s["history"],
        "broadening": s["changes"],
        "assumptions": plan["assumptions"],
        "warnings": warnings,
        "failed_ids": failed,
        "model_calls": model.count,
        "model": model.model_name,
        "local_fallback": model.used_fallback,
        "batches": s["batches"],
        "raw": s["raw"],
        "unique": len(s["rows"]),
        "relevant": n,
        "analyzed": n,
    }
    return MarketBrief(
        run_id=s["run_id"],
        generated=datetime.now(now.tzinfo),
        request=s["request"],
        summary=summary,
        demand={
            "raw": s["raw"],
            "unique": len(s["rows"]),
            "duplicates": s["duplicates"],
            "excluded": len(s["findings"]) - n,
            "unprocessed": len(failed),
            "relevant": n,
            "analyzed": n,
            "employers": len(employers),
            "top_employers": top,
            "recency": recency,
            "missing_date": n - len(dates),
            "missing_employer": n - sum(map(len, employers.values())),
        },
        compensation={
            "currency": currency,
            "period": "annual",
            "disclosed": len(disclosed),
            "disclosed_ids": disclosed,
            "disclosure_pct": round(100 * len(disclosed) / n, 1) if n else None,
            "usable": len(values),
            "median": median,
            "p25": q1,
            "p75": q3,
            "band": band,
        },
        skills=top_skills,
        insights=insights,
        recommendations={
            "title": edit.suggested_title,
            "salary_band": band,
            "skills": rank,
            "rationale": "Use the approved title and frequently observed skills. Consider the middle half of comparable pay when three or more observations exist.",
        },
        outlook=outlook,
        outlook_confidence=confidence(recent, n, min(coverage, len(dates) / max(1, n)), degraded),
        reason=reason,
        evidence=evidence,
        notes=notes,
        limitations=[
            "Job ads measure employer demand. Candidate supply and time-to-hire are unknown.",
            "Ranked API pages cover a sample. Overlapping provider totals are recorded separately.",
            "Salary estimates use range midpoints. Currency conversion is disabled.",
        ],
    )


def markdown(brief: dict | MarketBrief) -> str:
    b = MarketBrief.model_validate(brief)
    c = b.compensation
    lines = [
        f"# {b.recommendations['title']} · {b.notes['plan']['location']}",
        b.notes["source"]
        if not b.notes.get("source_url")
        else "[The Adzuna API](https://www.adzuna.co.uk)",
        b.summary,
        "## Hiring outlook",
        f"**{b.outlook}** — {b.reason}",
        f"Outlook confidence: {b.outlook_confidence}.",
        "## Market signals",
        f"Postings published in the last 7 / 14 / 30 days: {' / '.join(str(b.demand['recency'][str(d)]) for d in (7, 14, 30))}. Missing dates: {b.demand['missing_date']}.",
        f"Disclosed pay: {c['disclosed']} of {b.demand['relevant']} relevant postings. Comparable observations: {c['usable']}.",
        "Leading employers: "
        + (", ".join(f"{k} ({v})" for k, v in b.demand["top_employers"].items()) or "Unavailable")
        + ".",
        "## Evidence-backed findings",
    ]
    for i in b.insights + b.skills:
        pct = 100 * i.support / i.denominator if i.denominator else 0
        lines.append(
            f"- **{i.finding}** {i.confidence} confidence · {i.support}/{i.denominator} postings ({pct:.0f}%). {i.caveat} Evidence: {', '.join(i.ids[:4]) or 'none'}."
        )
    lines += [
        "## Recommendations",
        f"Suggested title: {b.recommendations['title']}",
        f"Annual salary band ({c['currency']}): {c['band'] or 'Insufficient evidence'}",
        f"Skills to emphasize: {', '.join(b.recommendations['skills']) or 'Insufficient evidence'}",
        b.recommendations["rationale"],
        "## Limitations",
        *b.limitations,
        "## Run notes",
        f"Retrieved {b.notes['retrieved']} ? {b.demand['raw']} raw, {b.demand['unique']} unique, {b.demand['analyzed']} analyzed.",
        f"Search window: {b.notes['plan']['days']} days. Target: {b.notes['plan']['target']}. Jobs tool calls: {len(b.notes['searches'])}.",
        *[
            f"Questions: {' '.join(turn['questions'])} Answer: {turn['answer']}"
            for turn in b.notes["clarification"]
        ],
        *b.notes["broadening"],
        *b.notes["assumptions"],
        *dict.fromkeys(b.notes["warnings"]),
    ]
    return "\n\n".join(lines) + "\n"

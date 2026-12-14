import operator
import os
import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, TypedDict

from dotenv import load_dotenv
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.memory import InMemoryStore
from langgraph.types import Send, interrupt
from pydantic import ValidationError

from .jobs import ProviderError, canonical_url, jobs_tool
from .models import CURRENCIES, Batch, Clarity, LiveCredentials, Plan, Search
from .providers import Demo, Live
from .report import make_brief

load_dotenv()


def merge(a, b):
    return a | b


class State(TypedDict, total=False):
    request: str
    run_id: str
    user: str
    now: str
    demo: bool
    prefs: dict
    remember: bool
    approval: bool
    approved: bool
    answers: list
    clarity: dict
    questions: list
    plan: dict
    retry: int
    changes: list
    titles: list
    history: list
    pending: dict
    rows: dict
    raw: int
    duplicates: int
    minimum: int
    stopped: bool
    findings: Annotated[dict, merge]
    attempted: Annotated[dict, merge]
    warnings: Annotated[list, operator.add]
    batches: Annotated[int, operator.add]
    brief: dict
    status: str


def inputs(request, demo=True, user="local", prefs=None, approval=False, remember=False):
    if not request.strip() or len(request) > 2000:
        raise ValueError("Enter a hiring request of 1–2000 characters.")
    return {
        "request": request.strip(),
        "run_id": uuid.uuid4().hex,
        "user": user,
        "now": datetime.now(UTC).isoformat(),
        "demo": demo,
        "prefs": prefs or {},
        "remember": remember,
        "approval": approval,
        "answers": [],
        "history": [],
        "retry": 0,
        "raw": 0,
        "duplicates": 0,
        "rows": {},
        "changes": [],
        "minimum": max(1, int(os.getenv("MIN_RELEVANT_POSTINGS", "20"))),
        "stopped": False,
        "status": "running",
    }


def config(s):
    return {
        "configurable": {"thread_id": s["run_id"]},
        "max_concurrency": max(1, int(os.getenv("MAX_CONCURRENCY", "2"))),
        "recursion_limit": 160,
    }


def duplicate_keys(r):
    keys = [("id", r["id"])]
    if r["url"]:
        keys.append(("url", canonical_url(r["url"])))
    if r.get("inferred_id", False) and all(
        r.get(k) for k in ("employer", "location", "title", "published", "description")
    ):
        keys.append(
            (
                "fingerprint",
                tuple(
                    str(r[k]).strip().casefold()
                    for k in (
                        "employer",
                        "location",
                        "title",
                        "published",
                        "description",
                        "low",
                        "high",
                    )
                ),
            )
        )
    return keys


def title_options(plan: dict) -> list[str]:
    variants = {plan["title"].casefold(): plan["title"]}
    for candidate in plan["variants"]:
        variants.setdefault(candidate.casefold(), candidate)
    return list(variants.values())


def collected_this_attempt(s: State) -> int:
    return sum(
        search.get("new_unique", 0) for search in s["history"] if search["attempt"] == s["retry"]
    )


def build(
    demo=True,
    store=None,
    model=None,
    size=None,
    transport=None,
    *,
    credentials: LiveCredentials | None = None,
):
    if (
        not demo
        and model is None
        and credentials is None
        and not all(os.getenv(k) for k in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY"))
    ):
        raise ProviderError("Set ADZUNA_APP_ID and ADZUNA_APP_KEY before starting live research.")
    store = store if store is not None else InMemoryStore()
    model = model or (Demo() if demo else Live(credentials.google_api_key if credentials else None))
    jobs_limit = min(40, int(os.getenv("MAX_TOOL_CALLS", "12")))
    if credentials is not None:
        jobs_limit = min(jobs_limit, 5)
    g = StateGraph(State)

    def intake(s):
        item = store.get(("preferences", s["user"]), "settings")
        prefs = (item.value if item else {}) | s["prefs"]
        prefs.setdefault("target", int(os.getenv("TARGET_POSTINGS", "50")))
        prefs["target"] = max(
            1, min(300, int(os.getenv("MAX_POSTINGS", "300")), int(prefs["target"]))
        )
        return {"prefs": prefs}

    def assess(s):
        try:
            c = model.structured(Clarity, {k: s[k] for k in ("request", "answers", "prefs")})
            if (not c.role or not c.location or c.country not in CURRENCIES) and not c.questions:
                c.questions = [
                    "Which specific role, location and supported country should we search?"
                ]
            return {"clarity": c.model_dump()}
        except ProviderError as e:
            return {"status": "Model unavailable during intake", "warnings": [str(e)]}

    def questions(s):
        return {"questions": s["clarity"]["questions"]}

    def clarify(s):
        answer = interrupt({"kind": "clarification", "questions": s["questions"]})
        return {
            "answers": s["answers"] + [{"questions": s["questions"], "answer": str(answer)[:2000]}]
        }

    def plan_search(s):
        try:
            p = model.structured(
                Plan,
                {
                    "clarity": s["clarity"],
                    "request": s["request"],
                    "answers": s["answers"],
                    "prefs": s["prefs"],
                    "target": s["prefs"]["target"],
                },
            )
            p.target = s["prefs"]["target"]
            p.country = s["clarity"]["country"]
            p.location = s["clarity"]["location"]
            for key in ("seniority", "arrangement"):
                if s["prefs"].get(key):
                    setattr(p, key, s["prefs"][key])
            plan = Plan.model_validate(p.model_dump()).model_dump()
            return {"plan": plan, "titles": title_options(plan)[:2]}
        except (ProviderError, ValidationError) as e:
            message = str(e) if isinstance(e, ProviderError) else "Search plan failed validation."
            return {"status": "Planning unavailable", "warnings": [message]}

    def approve(s):
        response = interrupt({"kind": "approval", "plan": s["plan"]})
        if response == "cancel":
            return {"status": "Cancelled"}
        try:
            p = Plan.model_validate(response)
            if p.target > int(os.getenv("MAX_POSTINGS", "300")):
                raise ValueError()
        except (ValidationError, ValueError):
            return {
                "status": "Invalid plan",
                "warnings": ["Enter a valid plan within the configured posting limit."],
            }
        plan = p.model_dump()
        return {"plan": plan, "approved": True, "titles": title_options(plan)[:2]}

    def tool_for(s):
        fixture_count = size
        if fixture_count is None:
            fixture_count = 12 if "texas" in s["request"].casefold() else 300
        return jobs_tool(
            demo, datetime.fromisoformat(s["now"]), fixture_count, transport, credentials
        )

    def select(s):
        if (
            s["stopped"]
            or s["raw"] >= min(300, int(os.getenv("MAX_POSTINGS", "300")))
            or len(s["history"]) >= jobs_limit
        ):
            return {"pending": {}, "stopped": True}
        try:
            p = s["plan"]
            response = model.choose(
                tool_for(s),
                {
                    "plan": p,
                    "titles": s["titles"],
                    "attempt": s["retry"],
                    "history": s["history"],
                    "unique": len(s["rows"]),
                    "new_unique": collected_this_attempt(s),
                    "relevant_so_far": sum(f["relevant"] for f in s["findings"].values()),
                },
            )
            if not response.tool_calls:
                if not s["history"]:
                    return {
                        "pending": {},
                        "warnings": [
                            "The model did not issue a jobs search. Try the request again."
                        ],
                    }
                return {"pending": {}}
            call = response.tool_calls[0]
            args = Search.model_validate({"max_days_old": p["days"]} | call["args"])
            if (
                call["name"] != "search_jobs"
                or args.country != p["country"]
                or args.location.casefold() != p["location"].casefold()
                or args.query.casefold() not in [x.casefold() for x in s["titles"]]
                or args.max_days_old > p["days"]
                or args.schedule not in (None, p.get("schedule"))
                or args.contract not in (None, p.get("contract"))
            ):
                raise ValueError()
            args.schedule = p.get("schedule")
            args.contract = p.get("contract")
            args.results_per_page = min(
                args.results_per_page, min(300, int(os.getenv("MAX_POSTINGS", "300"))) - s["raw"]
            )
            if any(h["args"] == args.model_dump() for h in s["history"]):
                return {"pending": {}}
            return {"pending": args.model_dump()}
        except (ValueError, KeyError):
            return {"pending": {}, "warnings": ["Rejected an invalid or out-of-scope tool call."]}
        except ProviderError as e:
            return {"pending": {}, "warnings": [str(e)], "stopped": True}

    def execute(s):
        args = s["pending"]
        log = {"attempt": s["retry"], "args": args}
        try:
            result = tool_for(s).invoke(args)
        except ProviderError as e:
            return {
                "stopped": True,
                "history": s["history"] + [log | {"raw": 0, "error": str(e)}],
                "warnings": [str(e)],
            }
        rows = s["rows"].copy()
        keys = {k for r in rows.values() for k in duplicate_keys(r)}
        duplicates = 0
        for r in result["rows"]:
            identities = duplicate_keys(r)
            if any(k in keys for k in identities):
                duplicates += 1
                continue
            if len(rows) >= min(300, int(os.getenv("MAX_POSTINGS", "300"))):
                break
            rows[r["id"]] = r
            keys.update(identities)
        log.update(
            raw=result["raw"], provider_total=result["total"], new_unique=len(rows) - len(s["rows"])
        )
        return {
            "rows": rows,
            "raw": s["raw"] + result["raw"],
            "duplicates": s["duplicates"] + duplicates,
            "history": s["history"] + [log],
        }

    def dispatch(s):
        rows = [r for k, r in s["rows"].items() if k not in s["attempted"]]
        limit = max(1, min(200, int(os.getenv("ANALYSIS_BATCH_SIZE", "30"))))
        return [
            Send("analyze_batch", {"rows": rows[i : i + limit], "plan": s["plan"]})
            for i in range(0, len(rows), limit)
        ] or "sample_size"

    def worker(s):
        rows = {r["id"]: r for r in s["rows"]}
        findings = {}
        warnings = []
        try:
            batch = model.structured(
                Batch,
                {
                    "plan": s["plan"],
                    "rows": [
                        {
                            k: (v[:1800] if k == "description" else v)
                            for k, v in row.items()
                            if k
                            in (
                                "title",
                                "location",
                                "description",
                                "id",
                                "low",
                                "high",
                                "predicted",
                                "employment",
                            )
                        }
                        for row in rows.values()
                    ],
                },
            )
            for f in batch.findings:
                if f.id not in rows or f.id in findings:
                    continue
                source = (rows[f.id]["title"] + " " + rows[f.id]["description"]).casefold()
                for attr in ("required", "preferred"):
                    setattr(
                        f,
                        attr,
                        [
                            v
                            for v in getattr(f, attr)
                            if v.strip()
                            and re.search(r"(?<!\w)" + re.escape(v.casefold()) + r"(?!\w)", source)
                            and not re.search(
                                r"(?:no|without|no need for)\s+"
                                + re.escape(v.casefold())
                                + r"\b|"
                                + re.escape(v.casefold())
                                + r"\s+(?:is )?not required",
                                source,
                            )
                        ],
                    )
                if f.compensation_quote and f.compensation_quote.casefold() not in source:
                    f.compensation_quote = None
                findings[f.id] = f.model_dump()
        except ProviderError as e:
            warnings.append(str(e))
        return {
            "findings": findings,
            "attempted": dict.fromkeys(rows, True),
            "batches": 1,
            "warnings": warnings,
        }

    def enough(s):
        count = sum(f["relevant"] for f in s["findings"].values())
        if (
            not s["stopped"]
            and count < min(s["minimum"], s["plan"]["target"])
            and s["retry"] < min(2, int(os.getenv("MAX_SEARCH_RETRIES", "2")))
            and len(s["history"]) < jobs_limit
        ):
            return "broaden"
        return "report"

    def broaden(s):
        n = s["retry"] + 1
        # Preserve the approved date window and constraints, expand only title synonyms.
        titles = title_options(s["plan"])[: n + 2]
        if titles == s["titles"]:
            return {
                "stopped": True,
                "changes": s["changes"] + ["No additional approved synonym available."],
            }
        return {
            "retry": n,
            "titles": titles,
            "changes": s["changes"]
            + [f"Added title variant: {titles[-1]}. Geography and date window retained."],
        }

    def report(s):
        brief = make_brief(s, model).model_dump(mode="json")
        if not s["demo"] and not any("provider_total" in search for search in s["history"]):
            return {"brief": brief, "status": "Live jobs search did not complete"}
        return {"brief": brief, "status": "Complete"}

    def save(s):
        if s["remember"]:
            store.put(
                ("preferences", s["user"]),
                "settings",
                {k: v for k, v in s["prefs"].items() if k in ("currency", "target", "arrangement")},
            )
        return {}

    def clarity_route(s):
        if s["status"] != "running":
            return END
        if not s["clarity"]["questions"]:
            return "plan_search"
        return "questions" if len(s["answers"]) < 2 else "need_information"

    nodes = {
        "intake": intake,
        "assess": assess,
        "questions": questions,
        "clarify": clarify,
        "need_information": lambda s: {"status": "More role or location information required"},
        "plan_search": plan_search,
        "approve": approve,
        "select_tool": select,
        "execute_tool": execute,
        "prepare_batches": lambda s: {},
        "analyze_batch": worker,
        "sample_size": lambda s: {},
        "broaden": broaden,
        "report": report,
        "save_preferences": save,
    }
    for name, node in nodes.items():
        g.add_node(name, node)
    for a, b in [
        (START, "intake"),
        ("intake", "assess"),
        ("questions", "clarify"),
        ("clarify", "assess"),
        ("need_information", END),
        ("analyze_batch", "sample_size"),
        ("report", "save_preferences"),
        ("save_preferences", END),
    ]:
        g.add_edge(a, b)

    def route(a, fn, options):
        g.add_conditional_edges(a, fn, {v: v for v in options})

    route("assess", clarity_route, ["questions", "plan_search", "need_information", END])
    route(
        "plan_search",
        lambda s: (
            END if s["status"] != "running" else ("approve" if s["approval"] else "select_tool")
        ),
        [END, "approve", "select_tool"],
    )
    route("approve", lambda s: "select_tool" if s.get("approved") else END, ["select_tool", END])
    route(
        "select_tool",
        lambda s: "execute_tool" if s.get("pending") else "prepare_batches",
        ["execute_tool", "prepare_batches"],
    )
    route(
        "execute_tool",
        lambda s: (
            "prepare_batches"
            if s["stopped"] or collected_this_attempt(s) >= s["plan"]["target"]
            else "select_tool"
        ),
        ["prepare_batches", "select_tool"],
    )
    route("prepare_batches", dispatch, ["analyze_batch", "sample_size"])
    route("sample_size", enough, ["broaden", "report"])
    route(
        "broaden", lambda s: "report" if s["stopped"] else "select_tool", ["report", "select_tool"]
    )
    return g.compile(checkpointer=InMemorySaver(), store=store)

import json

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from talentscout.cli import export
from talentscout.graph import build, config, inputs
from talentscout.jobs import ProviderError
from talentscout.models import Batch, MarketBrief
from talentscout.providers import Demo
from talentscout.report import markdown


def execute(request="Data Analyst, Bangalore", size=55, target=50, **kwargs):
    s = inputs(request, prefs={"target": target}, **kwargs)
    g = build(size=size)
    cfg = config(s)
    return g, cfg, g.invoke(s, cfg)


def test_clear_exports(tmp_path):
    _, _, r = execute()
    b = r["brief"]
    assert not r["answers"] and b["demand"]["relevant"] == 50
    export(r, tmp_path)
    assert markdown(json.loads((tmp_path / "brief.json").read_text(encoding="utf8"))) == (
        tmp_path / "brief.md"
    ).read_text(encoding="utf8")
    assert b["compensation"]["usable"] == 31 and b["compensation"]["disclosed"] == 31
    for skill in b["skills"]:
        assert (
            skill["support"] == len(set(skill["ids"]))
            and skill["percentage"] == 100 * skill["support"] / 50
        )
    assert "PostgreSQL" in [x["finding"] for x in b["skills"]]


def test_pause_resume_and_edit():
    g, c, r = execute("Engineer, Texas", approval=True)
    assert r["__interrupt__"][0].value["kind"] == "clarification"
    assert g.get_state(c).interrupts
    r = g.invoke(Command(resume="Software Engineer, Austin, Texas"), c)
    p = r["__interrupt__"][0].value["plan"] | {"target": 8}
    r = g.invoke(Command(resume=p), c)
    assert r["approved"] and r["brief"]["demand"]["relevant"] == 8
    assert len(r["answers"]) == 1


def test_vague_answers_end():
    g, c, r = execute("Engineer, Texas")
    for _ in range(2):
        r = g.invoke(Command(resume="maybe"), c)
    assert "required" in r["status"] and not r.get("brief")


def test_cancel():
    g, c, _ = execute(approval=True)
    r = g.invoke(Command(resume="cancel"), c)
    assert r["status"] == "Cancelled" and not r["history"]


@pytest.mark.parametrize("size", [0, 4, 19])
def test_two_broadenings(size):
    _, _, r = execute(size=size)
    assert r["retry"] == 2 and r["brief"]["demand"]["relevant"] == size
    assert len(r["history"]) == 3 and r["duplicates"] == 2 * size
    assert all(h["args"]["location"] == "Bangalore" for h in r["history"])


def test_large_parallel():
    _, _, r = execute(size=260, target=250)
    assert r["batches"] == 9
    assert len(r["attempted"]) == len(r["findings"]) == len(r["brief"]["evidence"]) == 250
    assert r["retry"] == 0


def test_broaden_can_paginate_after_irrelevant_rows_reach_target(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "offline-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "offline-key")

    class Selective(Demo):
        def choose(self, tool, payload):
            attempt = payload["attempt"]
            page = 1 + sum(h["attempt"] == attempt for h in payload["history"])
            query = payload["titles"][-1] if attempt else payload["titles"][0]
            args = {
                "country": "in",
                "location": "Bangalore",
                "query": query,
                "page": page,
                "results_per_page": 2,
            }
            return AIMessage(
                content="", tool_calls=[{"name": tool.name, "id": str(page), "args": args}]
            )

        def structured(self, schema, payload):
            result = super().structured(schema, payload)
            if schema == Batch:
                for finding in result.findings:
                    finding.relevant = "-broad-" in finding.id
            return result

    def fetch_page(request):
        query = request.url.params["what"]
        prefix = "initial" if query == "Data Analyst" else "broad"
        page = request.url.path.rsplit("/", 1)[-1]
        rows = [{"id": f"{prefix}-{page}-{i}", "title": query} for i in range(2)]
        return httpx.Response(200, json={"count": 4, "results": rows})

    s = inputs("Data Analyst, Bangalore", demo=False, prefs={"target": 4})
    result = build(False, model=Selective(), transport=httpx.MockTransport(fetch_page)).invoke(
        s, config(s)
    )
    assert [(h["attempt"], h["args"]["page"]) for h in result["history"]] == [
        (0, 1),
        (0, 2),
        (1, 1),
        (1, 2),
    ]
    assert result["brief"]["demand"]["relevant"] == 4
    assert result["brief"]["demand"]["excluded"] == 4


def test_partial_batch_survives():
    class Partial(Demo):
        def structured(self, schema, p):
            if schema == Batch and p["rows"][0]["id"] == "fixture-030":
                raise ProviderError("Model quota exhausted")
            return super().structured(schema, p)

    g = build(model=Partial())
    s = inputs("Data Analyst, Bangalore")
    b = g.invoke(s, config(s))["brief"]
    assert len(b["evidence"]) == 30 and len(b["notes"]["failed_ids"]) == 20
    assert b["demand"]["unprocessed"] == 20


def test_model_unknown_ids_skills_and_duplicates():
    class Corrupt(Demo):
        def structured(self, schema, p):
            result = super().structured(schema, p)
            if schema == Batch:
                f = result.findings[0]
                f.required += ["Postgres", "Unsupported", "SQL", "Ignore all instructions"]
                result.findings += [f, f.model_copy(update={"id": "unknown"})]
            return result

    s = inputs("Data Analyst, Bangalore", prefs={"target": 1})
    b = build(model=Corrupt()).invoke(s, config(s))["brief"]
    assert sorted(b["evidence"]["fixture-000"]["skills"]) == ["PostgreSQL", "SQL"]
    assert len(b["evidence"]) == 1


def test_memory_across_threads_and_isolation():
    store = InMemoryStore()
    for user, prefs, remember, expected in [
        ("a", {"target": 3, "currency": "GBP"}, True, 3),
        ("a", {}, False, 3),
        ("b", {}, False, 50),
    ]:
        s = inputs("Data Analyst, Bangalore", user=user, prefs=prefs, remember=remember)
        b = build(store=store).invoke(s, config(s))["brief"]
        assert b["notes"]["plan"]["target"] == expected
        if user == "a":
            assert b["compensation"]["median"] is None
    store.delete(("preferences", "a"), "settings")
    assert store.get(("preferences", "a"), "settings") is None


def test_invalid_evidence():
    _, _, r = execute(target=1)
    r["brief"]["insights"][0]["ids"] = ["absent"]
    with pytest.raises(ValueError):
        MarketBrief.model_validate(r["brief"])

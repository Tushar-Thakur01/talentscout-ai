from pathlib import Path

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.types import Command

from talentscout.cli import export
from talentscout.graph import build, config, inputs
from talentscout.jobs import ProviderError, fetch
from talentscout.models import Clarity, Plan, Search
from talentscout.providers import Demo, Live


@pytest.fixture
def args(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "test-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "test-key")
    monkeypatch.setattr("talentscout.jobs.time.sleep", lambda t: None)
    return Search(country="gb", location="London", query="Accountant")


@pytest.mark.parametrize("error", [429, 500, 503, "timeout"])
def test_transport_recovers(args, error):
    calls = []

    def response(req):
        calls.append(req.url.host)
        if len(calls) == 1:
            if error == "timeout":
                raise httpx.ReadTimeout("simulated")
            return httpx.Response(error, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"results": []})

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        assert fetch(args, client) == {"results": []}
    assert calls == ["api.adzuna.com"] * 2


@pytest.mark.parametrize("code,body", [(401, {}), (403, {}), (200, {"missing": []})])
def test_permanent_error(args, code, body):
    calls = []

    def respond(req):
        calls.append(1)
        return httpx.Response(code, json=body)

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as client,
        pytest.raises(ProviderError) as e,
    ):
        fetch(args, client)
    assert calls == [1] and "test-key" not in str(e.value)


def service(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "unit-test-key")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_REQUESTS_PER_MINUTE", "1000")
    monkeypatch.setenv("ENABLE_OLLAMA_FALLBACK", "false")
    return Live()


def test_authenticated_adapter_and_bound_tool_offline(args, monkeypatch):
    live = service(monkeypatch)
    calls = []
    original = type(live.model).bind_tools

    def bind(self, tools, **kwargs):
        bound = original(self, tools, **kwargs)
        assert bound.kwargs["tools"]
        calls.append(tools[0].name)
        return RunnableLambda(
            lambda _: AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call",
                        "name": "search_jobs",
                        "args": {
                            "country": "gb",
                            "location": "London",
                            "query": "Senior Backend Engineer",
                            "results_per_page": 1,
                        },
                    }
                ],
            )
        )

    monkeypatch.setattr(type(live.model), "bind_tools", bind)
    monkeypatch.setattr(live, "structured", Demo().structured)
    s = inputs("Senior Backend Engineer, London", False, prefs={"target": 1})
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            json={
                "count": 9,
                "results": [
                    {
                        "id": "123",
                        "title": "Senior Backend Engineer",
                        "description": "Required: Python.",
                        "company": {"display_name": "Example"},
                        "location": {"display_name": "London"},
                    }
                ],
            },
        )
    )
    r = build(False, model=live, transport=transport).invoke(s, config(s))
    assert r["history"][0]["provider_total"] == 9 and calls == ["search_jobs"]
    assert len(r["brief"]["evidence"]) == 1


def test_failed_live_fetch_preserves_warning_and_honors_plan_window(args):
    class ShortWindow(Demo):
        def structured(self, schema, payload):
            result = super().structured(schema, payload)
            if schema is Plan:
                result.days = 7
            return result

        def choose(self, tool, payload):
            response = super().choose(tool, payload)
            del response.tool_calls[0]["args"]["max_days_old"]
            return response

    def bad_request(request):
        assert request.url.params["max_days_old"] == "7"
        return httpx.Response(400)

    state = inputs("Data Analyst, Bangalore", demo=False)
    graph = build(False, model=ShortWindow(), transport=httpx.MockTransport(bad_request))
    result = graph.invoke(state, config(state))
    assert result["status"] == "Live jobs search did not complete"
    assert result["brief"]["demand"]["raw"] == 0
    assert result["brief"]["notes"]["errors"] == ["Jobs API rejected the request (HTTP 400)."]


def test_quota_stops_calls(monkeypatch):
    live = service(monkeypatch)

    def fail(msg):
        raise RuntimeError("429 RESOURCE_EXHAUSTED")

    for _ in range(2):
        with pytest.raises(ProviderError, match="quota"):
            live.call(lambda m: RunnableLambda(fail), "test", {})
    assert live.count == 1


def test_quota_switches_to_local_even_with_zero_retries(monkeypatch):
    live = service(monkeypatch)
    monkeypatch.setenv("MAX_LLM_RETRIES", "0")
    monkeypatch.setenv("ENABLE_OLLAMA_FALLBACK", "true")
    local = object()
    monkeypatch.setattr("talentscout.providers.local_model", lambda: local)
    requests = []

    def build(model):
        def invoke(_):
            requests.append(model)
            if model is not local:
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            return Clarity(role="Accountant")

        return RunnableLambda(invoke)

    assert live.call(build, "test", {}).role == "Accountant"
    assert live.call(build, "test", {}).role == "Accountant"
    assert live.used_fallback and live.quota and live.model_name == "qwen3:4b"
    assert requests[0] is not local and requests[1:] == [local, local]
    assert live.count == 3


def test_malformed_then_valid(monkeypatch):
    live = service(monkeypatch)
    calls = []

    def invoke(msg):
        calls.append(msg)
        if len(calls) == 1:
            raise ValueError()
        return Clarity(role="Engineer")

    assert live.call(lambda m: RunnableLambda(invoke), "test", {}).role == "Engineer"
    assert len(calls) == 2 and "validation" in calls[-1][-1][1]


def test_budget(monkeypatch):
    live = service(monkeypatch)
    live.budget = 0
    with pytest.raises(ProviderError, match="budget"):
        live.reserve()


def test_rate_limit(monkeypatch):
    import talentscout.providers as p

    live = service(monkeypatch)
    monkeypatch.setenv("LLM_REQUESTS_PER_MINUTE", "1")
    clock = [0.0]
    monkeypatch.setattr(p, "_times", p.deque())
    monkeypatch.setattr(p.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(p.time, "sleep", lambda t: clock.__setitem__(0, clock[0] + t))
    live.reserve()
    live.reserve()
    assert clock[0] == 60 and live.count == 2


@pytest.mark.live
@pytest.mark.parametrize(
    ("request_text", "answer", "country", "name"),
    [
        ("Data Analyst, Bangalore", None, "in", "clear_request"),
        (
            "Engineer, Texas",
            "Mid-level Software Engineer in Austin, Texas, USA.",
            "us",
            "ambiguous_request",
        ),
    ],
    ids=["clear-bangalore", "ambiguous-texas"],
)
def test_live_smoke(monkeypatch, request_text, answer, country, name):
    import os

    if os.getenv("AUTHORIZE_LIVE_TEST") != "yes":
        pytest.skip("Requires explicit live-test authorization")
    # One actual jobs request per case, even if the provider returns an error.
    for key, value in {
        "MAX_TOOL_CALLS": "1",
        "MAX_HTTP_RETRIES": "0",
        "MAX_POSTINGS": "5",
        "MAX_LLM_CALLS_PER_RUN": "8",
        "MAX_LLM_RETRIES": "1",
        "MAX_CONCURRENCY": "1",
    }.items():
        monkeypatch.setenv(key, value)
    state = inputs(request_text, False, prefs={"target": 3})
    graph = build(False)
    thread = config(state)
    result = graph.invoke(state, thread)
    if answer:
        assert graph.get_state(thread).interrupts, result["status"]
        assert result["__interrupt__"][0].value["kind"] == "clarification"
        result = graph.invoke(Command(resume=answer), thread)
        assert result["run_id"] == state["run_id"]
        assert result["answers"][-1]["answer"] == answer
    assert not result.get("__interrupt__"), "Unexpected clarification or approval pause"
    brief = result.get("brief")
    assert brief, (result["status"], result["warnings"])
    assert brief["notes"]["source"] == "Adzuna"
    assert len(result["history"]) == 1 and "provider_total" in result["history"][0], result[
        "warnings"
    ]
    assert result["history"][0]["args"]["country"] == country
    assert brief["demand"]["raw"] >= 1
    assert brief["demand"]["analyzed"] >= 1, brief["notes"]["warnings"]
    if output := os.getenv("LIVE_SAMPLE_OUTPUT"):
        export(result, Path(output) / name)
    print(
        f"{name}: {brief['demand']['raw']} retrieved, {brief['demand']['analyzed']} analyzed, {brief['notes']['model_calls']} model requests."
    )

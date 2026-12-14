"""Exercise the real LangChain Gemini request builder and response parser offline."""

from collections import deque

import httpx
import pytest
from google.genai import types
from google.genai.models import Models

from talentscout.graph import build, config, inputs
from talentscout.models import Batch, Clarity, Editorial, Finding, LiveCredentials, Plan


@pytest.mark.parametrize("session_keys", [False, True])
def test_gemini_sdk_boundary(monkeypatch, session_keys):
    monkeypatch.setenv("GOOGLE_API_KEY", "offline-test")
    monkeypatch.setenv("ADZUNA_APP_ID", "offline-test")
    monkeypatch.setenv("ADZUNA_APP_KEY", "offline-test")
    monkeypatch.setenv("LLM_REQUESTS_PER_MINUTE", "1000")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setattr("talentscout.providers._times", deque(maxlen=0))
    credentials = (
        LiveCredentials(
            google_api_key="visitor-gemini",
            adzuna_app_id="visitor-jobs-id",
            adzuna_app_key="visitor-jobs-key",
        )
        if session_keys
        else None
    )
    replies = iter(
        [
            Clarity(role="Accountant", location="London", country="gb"),
            Plan(
                title="Accountant",
                variants=["Financial Accountant"],
                location="London",
                country="gb",
                days=30,
                target=1,
                mandatory=["Full-time permanent employment"],
                schedule="full_time",
                contract="permanent",
                assumptions=[],
                rationale="Use the requested role.",
            ),
            {
                "country": "gb",
                "location": "London",
                "query": "Financial Accountant",
                "page": 1,
                "results_per_page": 1,
                "max_days_old": 30,
            },
            Batch(
                findings=[
                    Finding(id="adzuna-gb-100", relevant=True, required=["Excel"], preferred=[])
                ]
            ),
            Editorial(suggested_title="Accountant", lead_skill="excel"),
        ]
    )
    modes = []

    def respond(self, *, model, contents, config):
        assert self._api_client.api_key == ("visitor-gemini" if session_keys else "offline-test")
        reply = next(replies)
        if isinstance(reply, dict):
            assert config.tools and config.tools[0].function_declarations[0].name == "search_jobs"
            part = types.Part(function_call=types.FunctionCall(name="search_jobs", args=reply))
            modes.append("tool")
        else:
            assert config.response_json_schema or config.response_schema
            part = types.Part(text=reply.model_dump_json())
            modes.append("schema")
        return types.GenerateContentResponse(
            candidates=[
                types.Candidate(
                    content=types.Content(role="model", parts=[part]), finish_reason="STOP"
                )
            ]
        )

    monkeypatch.setattr(Models, "generate_content", respond)

    def jobs(req):
        assert req.url.params["app_id"] == ("visitor-jobs-id" if session_keys else "offline-test")
        assert req.url.params["app_key"] == ("visitor-jobs-key" if session_keys else "offline-test")
        assert req.url.params["what"] == "Financial Accountant"
        assert req.headers["Accept"] == "application/json"
        assert req.url.params["full_time"] == req.url.params["permanent"] == "1"
        assert "part_time" not in req.url.params
        return httpx.Response(
            200,
            json={
                "count": 7,
                "results": [
                    {
                        "id": "100",
                        "title": "Financial Accountant",
                        "description": "Excel required. GBP 50,000 per year",
                        "salary_min": 50000,
                        "salary_max": 50000,
                        "salary_is_predicted": "0",
                    }
                ],
            },
        )

    state = inputs("Accountant, London", False, prefs={"target": 1})
    cfg = config(state)
    graph = build(False, transport=httpx.MockTransport(jobs), credentials=credentials)
    r = graph.invoke(state, cfg)
    assert modes == ["schema", "schema", "tool", "schema", "schema"], (r["status"], r["warnings"])
    assert r["brief"]["compensation"]["median"] == 50000
    assert r["brief"]["notes"]["model_calls"] == 5
    assert "visitor-" not in repr(graph.get_state(cfg).values)

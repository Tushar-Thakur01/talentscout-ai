# TalentScout AI

**Evidence-Backed Talent Market Intelligence**

A recruitment lead can enter a role and location, resolve ambiguity, and get a brief showing who is hiring, how recently they advertised, which skills recur, and what the disclosed pay supports. Every insight carries its supporting posting IDs. The dashboard, command line and sample generator use the same checkpointed graph.

## Quick start

Use Python 3.12. From the repository root in PowerShell:

```powershell
python -m pip install --user uv
python -m uv venv --python 3.12
python -m uv pip install --python .venv/Scripts/python.exe -r requirements.txt
.\.venv\Scripts\python -m streamlit run app.py
```

If Python 3.12 is already registered with the Windows launcher, the standard-library alternative is `py -3.12 -m venv .venv` followed by `.venv/Scripts/python -m pip install -r requirements.txt`. On macOS or Linux use `python3.12 -m venv .venv` and `.venv/bin/python` for subsequent commands. Open the local address printed by Streamlit.

Start with **Engineer, Texas**, answer **Mid-level Software Engineer, Austin, Texas**, and optionally review the search plan. The synthetic Texas example exercises a thin market and two broadening attempts. Other demo locations include Bangalore, London and New York. A target of 250 exercises parallel analysis. Demo mode requires zero credentials and makes zero provider requests. Arbitrary role/location interpretation in supported countries uses live mode.

## Command line and exports

After activating the environment, run:

```shell
python -m talentscout.cli --demo --request "Data Analyst, Bangalore" --out exports/analyst
python -m talentscout.cli --demo --approve --request "Engineer, Texas"
python -m scripts.generate_samples
python -m pytest -q
python -m ruff check .
```

[Clear example](samples/demo/clear_request/brief.md) · [Ambiguous example](samples/demo/ambiguous_request/brief.md) · [Clarification transcript](samples/demo/ambiguous_request/clarification.json)

The sample directories include the request, JSON and Markdown briefs, evidence and run notes. Synthetic sources are labeled throughout. The JSON retains all supporting IDs. Markdown shows the first four per insight. The UI allows filtering by insight, employer, skill or title. CSV export is available for fixture evidence.

## Live setup at zero cost

1. Create a Gemini Developer API key in a Google AI Studio **free-tier project with billing disabled**. Confirm the model and account quota in AI Studio. The app cannot control a billing-enabled account. The default is `gemini-3.5-flash-lite`. The configurable allowlist also includes `gemini-3.1-flash-lite`. Free-tier data may be used to improve Google's products. Use nonconfidential hiring requests and data appropriate to the provider terms. [AI Studio keys](https://aistudio.google.com/api-keys) · [Pricing](https://ai.google.dev/gemini-api/docs/pricing) · [Model capabilities](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) · [Rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)
2. Register with Adzuna using accurate contact, organization and intended-use information. The published terms describe a free evaluation key without payment details. Access is discretionary and account-specific limits appear in the developer account. Commercial analysis needs written agreement. Use personal assessment runs within those terms. Keep live artifacts local until redistribution and attribution requirements have been checked. [Registration](https://developer.adzuna.com/signup) · [Terms](https://developer.adzuna.com/docs/terms_of_service) · [Endpoint schema and country list](https://developer.adzuna.com/swagger/spec/test2.json)
3. In the public dashboard, select **Live** and enter all three credentials in the masked fields. The visitor supplies the credentials for each run. For local CLI use, copy `.env.example` to `.env` and set `GOOGLE_API_KEY`, `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`, then use `--live`. To let a private dashboard read those credentials, set `ENABLE_LIVE_UI=true` and restart the process.
4. Run the commands below when ready to use free quota. The two live smoke cases are separately gated by `AUTHORIZE_LIVE_TEST=yes` and each allows one Adzuna request. Optionally set `LIVE_SAMPLE_OUTPUT=samples/live/assessment-check` to save the verified low-volume runs. Live evidence goes to ignored directories.

```shell
python -m talentscout.cli --live --request "Data Analyst, Bangalore" --out exports/live-analyst
python -m scripts.generate_samples --live
python -m pytest -m live -q
```

Live search covers the 19 configured country codes: at, au, be, br, ca, ch, de, es, fr, gb, in, it, mx, nl, nz, pl, sg, us and za. Source data and advert links come from [The Adzuna API](https://www.adzuna.co.uk).

## Graph and budgets

```mermaid
flowchart TD
    Start --> intake --> assess
    assess -->|Ambiguous| questions --> clarify -->|Same-thread resume| assess
    assess -->|Still vague after two answers| need_information --> End
    assess -->|Clear| plan_search
    assess -->|Provider failure| End
    plan_search -->|Planning failure| End
    plan_search -->|Review enabled| approve
    approve -->|Cancel or invalid| End
    approve -->|Approved| select_tool
    plan_search -->|Review disabled| select_tool
    select_tool -->|Validated call| execute_tool
    execute_tool -->|More pages possible| select_tool
    execute_tool -->|Target or service stop| prepare_batches
    select_tool -->|Finished or budget reached| prepare_batches
    prepare_batches -->|Send each unseen batch| analyze_batch --> sample_size
    prepare_batches -->|No unseen IDs| sample_size
    sample_size -->|Thin evidence and retries left| broaden
    broaden -->|Another approved synonym| select_tool
    broaden -->|No safe expansion| report
    sample_size -->|Enough or limit reached| report
    report --> save_preferences --> End
```

LangGraph handles state, routing, parallel workers, checkpoints and the preference Store. LangChain binds the validated search tool and requests Pydantic model outputs. HTTPX performs scoped GET requests. Python computes the statistics. Streamlit renders the same validated report used by the CLI. Exact package versions are in `requirements.txt`.

The default target is 50 postings, the minimum is 20 and the initial search window is 30 days. A run permits up to 300 retrieved postings, 12 jobs tool calls and two title expansions. The default model allowance is 25 requests across intake, planning, tool selection, batch analysis and editorial review. The process shares a five-requests-per-minute cloud limiter. A run permits two concurrent workers and at most two model retries. Set `MAX_HTTP_RETRIES=0` to make at most one Adzuna HTTP request per tool invocation. `MAX_TOOL_CALLS` sets the invocation limit per run. Provider totals for overlapping searches stay separate. See [.env.example](.env.example) for settings.

Optional local inference uses a locally installed Ollama server and model. Install `requirements-ollama.txt` after the base requirements. Set `LLM_PROVIDER=ollama` or opt into `ENABLE_OLLAMA_FALLBACK=true`. The default local model is `qwen3:4b`. Install a model yourself if desired. No model is downloaded by the application. Local inference still needs an Adzuna key for live jobs. [Ollama model](https://ollama.com/library/qwen3:4b) · [Structured output](https://docs.ollama.com/capabilities/structured-outputs)

## Reading a brief

- **Demand.** Retrieved, duplicate, unique, excluded, unprocessed and relevant counts answer different questions. Recent-posting windows include today and the preceding 6, 13 or 29 UTC calendar days. Employer charts omit unknown names.
- **Pay.** An advertised range contributes its midpoint, a single bound contributes that observation. Comparable pay requires a known currency, period and explicit non-predicted indicator. Twelve months, 52 weeks, five days/week and 40 hours/week are the defaults. Currency mismatches stay outside the distribution. Provider pay without a reliable period can count toward disclosure while remaining outside the median. Quartiles use linear interpolation across the entire sample. A recommended band requires at least three comparable observations.
- **Skills.** The model extracts posting-level required and preferred terms. The worker checks source text and filters common negations. Aliases and duplicate mentions collapse before ranking. The denominator is successfully analyzed relevant postings.
- **Confidence.** High needs at least 50 analyzed relevant ads, ten supporting IDs, 80% relevant data coverage, and a clean search. Medium needs 20, five and 50% respectively. Sample and support cutoffs are configurable. Salary confidence uses usable pay coverage, employer observations use employer completeness, and every category is limited by extraction coverage. These are engineering heuristics.
- **Outlook.** A small sample yields a conservative Competitive label and a thin-evidence explanation. Otherwise high recent demand across numerous employers can yield Hard to fill; concentrated, older demand can yield Favourable. Actual applicant supply, time-to-hire and competitive offers remain unknown.

## Repository guide

| Location | Purpose |
|---|---|
| `app.py`, `talentscout/cli.py` | Interactive dashboard and terminal entry points |
| `talentscout/graph.py`, `models.py` | State, node routing, interrupts, validation contracts |
| `talentscout/providers.py`, `jobs.py` | Prompt and model integration, request limits, jobs tool and normalization |
| `talentscout/pay.py`, `report.py` | Pay evidence, statistics, recommendations, validated JSON and Markdown |
| `tests/`, `scripts/`, `samples/demo/` | Offline checks, authorized live smoke, reproducible fixtures |
| `docs/` | Architecture, technical write-up, limitations, deployment |
| `.github/workflows/`, `.streamlit/`, `Dockerfile` | CI, dashboard theme and container entry point |

[Architecture and state](docs/architecture.md) ? [Technical write-up](docs/writeup.md) ? [Deployment](docs/deployment.md) ? [Limitations](docs/limitations.md)

Priorities for further work are labeled relevance evaluations, persistent checkpoints with retention controls, additional licensed job sources, and candidate-supply evidence.

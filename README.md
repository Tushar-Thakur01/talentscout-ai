# TalentScout AI

TalentScout turns a hiring request into a market brief backed by job postings. Enter a role and location to see who is hiring, what employers disclose about pay, and which skills recur. If the request is vague, TalentScout asks a question and resumes the same run after you answer.

[Open the hosted app](https://tushar-thakur01-talentscout-ai-app-5tedty.streamlit.app/) · [Read the one-page technical write-up](docs/writeup.md) · [View the architecture and state](docs/architecture.md) · [See GitHub test results](https://github.com/Tushar-Thakur01/talentscout-ai/actions)

## Try it in the browser

1. [Open TalentScout](https://tushar-thakur01-talentscout-ai-app-5tedty.streamlit.app/) and keep **Demo** selected. Demo works without API keys and uses labeled synthetic postings.
2. Enter **Data Analyst, Bangalore** and select **Start analysis**. The graph goes straight to research.
3. Try **Engineer, Texas** next. When the graph pauses, enter **Mid-level Software Engineer, Austin, Texas** and select **Resume analysis**. Turn on **Review search plan** to approve, edit, or cancel the plan before fetching.
4. Open **Evidence explorer** to inspect the postings behind a finding. Download the brief as **JSON** or **Markdown**.

For real-time postings, choose **Live** and enter your Gemini API key and Adzuna application ID and key in the masked fields. Each run uses the visitor's own quota. Keys stay outside the graph checkpoint and exports, and the dashboard clears the fields after submission. Use a Gemini Developer API project with billing disabled. [Get a Gemini key](https://aistudio.google.com/api-keys) · [Register for Adzuna](https://developer.adzuna.com/signup)

## Assessment deliverables

| Deliverable | Where to find it |
|---|---|
| Public repository | [Source on GitHub](https://github.com/Tushar-Thakur01/talentscout-ai) and [.env.example](.env.example) |
| Clear sample | **Data Analyst, Bangalore**. No clarification. [Markdown](samples/demo/clear_request/brief.md) · [JSON](samples/demo/clear_request/brief.json) |
| Ambiguous sample | **Engineer, Texas**. Pauses and resumes as an Austin software engineering search. [Questions and answer](samples/demo/ambiguous_request/clarification.json) · [Markdown](samples/demo/ambiguous_request/brief.md) · [JSON](samples/demo/ambiguous_request/brief.json) |
| One-page write-up | [Architecture, human review, failure modes, and next steps](docs/writeup.md) |
| Walkthrough | The 2–3 minute screen-recorded walkthrough is a separate submission item. |
| Hosted application | [Streamlit dashboard](https://tushar-thakur01-talentscout-ai-app-5tedty.streamlit.app/) |

The checked-in samples use synthetic fixtures so reviewers can reproduce both flows without keys. Both scenarios also passed authenticated Gemini and Adzuna tests. The Bangalore check fetched and analyzed five postings. The Texas check resumed on the same thread, retrieved five Austin postings, and analyzed one as relevant. These small samples verify the workflow. Full live exports remain local under Git-ignored paths. [Adzuna API terms](https://developer.adzuna.com/docs/terms_of_service)

## How it works

```mermaid
flowchart TD
    A["Enter role and location"] --> B{"Clear enough to search?"}
    B -->|No| C["Pause for clarification"]
    C -->|Resume same thread| B
    B -->|Yes| D["Plan titles, location, and dates"]
    D --> E["Optional plan approval"]
    E -->|Approve or skip| F["Fetch and deduplicate postings"]
    E -->|Cancel| Z["End run"]
    F --> G["Analyze new postings in parallel"]
    G --> H{"Enough relevant evidence?"}
    H -->|Too few, retries remain| I["Broaden approved titles"]
    I --> F
    H -->|Enough or retries exhausted| J["Validate and export market brief"]
```

| Feature | Implementation |
|---|---|
| Explicit decision points | A typed LangGraph `StateGraph` stores the request, plan, postings, and findings. Conditional edges choose whether to ask for clarification and whether to broaden the search. |
| Human review | `interrupt()` pauses for clarification or optional plan approval. `Command(resume=...)` resumes the same thread through a checkpointer. Two inconclusive answers end the run with a request for more detail. |
| Real jobs tool | Gemini chooses approved title variants and pages through a LangChain `@tool` bound to Adzuna. The graph validates the arguments, removes duplicate postings, and permits at most two title expansions within scope. |
| Batched analysis | LangGraph `Send` dispatches unseen postings to parallel workers. Results merge by posting ID before Python computes counts and percentiles. The offline test suite exercises 250 unique postings in nine batches. |
| Structured evidence | Pydantic validates the brief and checks supporting posting IDs. JSON and Markdown render from the same validated data. |
| Errors and preferences | Bounded retries handle malformed model responses and temporary provider errors. Partial evidence remains available with warnings. A LangGraph Store carries opted-in settings across runs in the browser session. |

See the [node and state reference](docs/architecture.md) for the full graph and field definitions.

## What the brief contains

- **Summary and demand** cover the role, location, relevant postings, recent activity, and leading employers in the sample.
- **Compensation** reports the median, middle 50 percent, and share of ads disclosing pay. Comparable advertised pay is annualized within the reporting currency. Predicted pay, unknown periods, and different currencies stay outside the salary range.
- **Skills and recommendations** count each normalized skill once per posting and suggest a posting title, salary band where supported, and skills to emphasize.
- **Evidence and outlook** attach posting IDs, a count, and High, Medium, or Low confidence to each insight. The brief selects one outlook from Favourable, Competitive, or Hard to fill with a one-line reason.
- **Run notes** record clarification, assumptions, search attempts, posting totals, and warnings.

The default **High** threshold requires 50 analyzed relevant ads, at least 10 supporting postings, 80% coverage, and a clean search. **Medium** requires 20 ads, 5 supporting postings, and 50% coverage. Other insights are **Low**. Coverage is measured for the evidence used by each insight, so sparse disclosed pay can lower salary confidence even when there are many postings.

[Read about confidence, coverage, and pay normalization](docs/limitations.md) · [See the statistics and evidence logic](talentscout/report.py)

## Run locally

Use **Python 3.12**. On Windows PowerShell:

```powershell
git clone https://github.com/Tushar-Thakur01/talentscout-ai.git
cd talentscout-ai
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m streamlit run app.py
```

If Python 3.12 is managed with uv, use `uv venv --python 3.12` and `uv pip install --python .venv/Scripts/python.exe -r requirements.txt`. On macOS or Linux, use `python3.12 -m venv .venv` and `.venv/bin/python` for the commands below. Open the local URL printed by Streamlit.

### Command line and tests

After activating the virtual environment:

```shell
python -m talentscout.cli --demo --request "Data Analyst, Bangalore" --out exports/analyst
python -m talentscout.cli --demo --approve --request "Engineer, Texas"
python -m scripts.generate_samples
python -m pytest -q -m "not live"
python -m ruff check .
```

GitHub Actions runs the offline suite and regenerates the demo examples. The live tests use real provider calls and require explicit opt-in.

### Local live mode

Copy [.env.example](.env.example) to a local `.env` and set `GOOGLE_API_KEY`, `ADZUNA_APP_ID`, and `ADZUNA_APP_KEY`. The `.env` file is ignored by Git. Run:

```shell
python -m talentscout.cli --live --request "Data Analyst, Bangalore" --out exports/live-analyst
```

Set `AUTHORIZE_LIVE_TEST=yes` before running `python -m pytest -m live -q`. Each live case allows one Adzuna request. Set `LIVE_SAMPLE_OUTPUT=samples/live/assessment-check` if you also want local copies of the validated outputs. Hosted public live runs allow up to five Adzuna requests with automatic retries disabled. Provider quotas depend on the account. [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) · [Rate limits](https://ai.google.dev/gemini-api/docs/rate-limits) · [Adzuna documentation](https://developer.adzuna.com/overview)

[Deployment and private live settings](docs/deployment.md) · [Pinned dependencies](requirements.txt)

## Known limitations

- Job ads provide a partial view of hiring demand. The outlook is a directional interpretation of posting activity, and the data cannot establish candidate supply or time-to-hire.
- Compensation coverage varies. Unknown periods, predicted pay, and currency mismatches can leave too few observations for a recommended band.
- Short ad descriptions and model interpretation can miss relevant roles, skills, or pay details. Thin samples and partial searches are flagged in the brief.
- Checkpoints and preferences are held in memory. Reconnecting, restarting, or redeploying can clear them. Live calls also depend on provider availability and free-tier limits.

## Where to look in the code

| Path | Purpose |
|---|---|
| [app.py](app.py) and [CLI](talentscout/cli.py) | Dashboard and command-line entry points |
| [graph.py](talentscout/graph.py) and [models.py](talentscout/models.py) | State, routing, interrupts, and output schemas |
| [providers.py](talentscout/providers.py) and [jobs.py](talentscout/jobs.py) | Gemini integration, tool calling, and Adzuna normalization |
| [pay.py](talentscout/pay.py) and [report.py](talentscout/report.py) | Pay handling, aggregation, evidence, and exports |
| [tests](tests/) and [samples](samples/) | Verification and reproducible example runs |

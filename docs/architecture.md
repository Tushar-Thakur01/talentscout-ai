# Architecture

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

The sample-size decision follows batch classification. This order makes the threshold depend on **relevant** ads. Subsequent searches classify only unseen IDs. Each broadening pass has its own newly retrieved count, so irrelevant results from earlier passes cannot consume its page allowance. The model can choose a title, page, page size and age constraint within a plan. An explicit schedule or contract type maps to an Adzuna filter and remains fixed during broadening. Each model decision receives previous arguments, result counts, and the number of results already judged relevant. Transport errors stop new searches and preserve previous rows. The compiler registers conditional routes explicitly, including empty batches and terminal errors.

## State dictionary

Nested request, search and evidence fields follow the Pydantic contracts in `models.py`. The graph stores JSON-compatible dictionaries. Inputs initialize counters and identity. The run-scoped provider keeps private credentials, a lock and the request budget outside checkpoints.

| Field | Type | Writer → reader and purpose |
|---|---|---|
| request | str | Input → intake, clarity, planner and report. Original natural-language brief. |
| run_id | str | Input → thread configuration and export. UUID isolates a run. |
| user | str | Interface → intake/save. Private namespace for opted-in settings. |
| now | str | Input → fetch and report. ISO UTC retrieval reference and recency cutoff. |
| demo | bool | Input → report and interface. Explicit source provenance. |
| prefs | dict | Input/intake → planner and report. Currency, target, seniority and arrangement. |
| remember | bool | Input → save. Explicit consent for selected settings. |
| approval | bool | Input → plan route. Enables second interrupt. |
| approved | bool | Approval → route. Validated plan accepted. |
| answers | list | Clarification → clarity, planner and notes. Questions paired with answers. |
| clarity | dict | Assess → questions and plan. Role, location, country and questions. |
| questions | list | Questions → clarify. Freezes the prompt before interrupt replay. |
| plan | dict | Planner/approval → selection, workers and report. Title, variants, place, age, constraints, target, assumptions. |
| retry | int | Broadening → routes and report. Completed expansion count. |
| changes | list | Broadening → notes. Records each change or exhausted alternatives. |
| titles | list | Planning/approval/broadening → tool selection. Permitted titles this attempt. |
| history | list | Execute → selection, cap checks and notes. Validated calls, attempts, per-call totals and errors. |
| pending | dict | Select → execute. Next validated tool arguments or empty. |
| rows | dict | Execute → dispatch/report. Unique normalized ads keyed by ID. |
| raw | int | Execute → cap checks and demand. Actual retrieved row count. |
| duplicates | int | Execute → report. Repeat rows encountered. |
| minimum | int | Input → sample-size route. Target-specific minimum capped at requested target. |
| stopped | bool | Selection, execution or broadening → route. Forces evidence-preserving completion. |
| findings | dict | Parallel workers → sample size and report. ID-keyed semantic classifications and skills. |
| attempted | dict | Parallel workers → dispatch. Set-like ID map prevents reanalysis after broadening. |
| warnings | list | Nodes/workers → interface and report. Append reducer preserves parallel warnings. |
| batches | int | Workers → notes. Additive reducer counts completed worker tasks. |
| brief | dict | Report → interface/export. Pydantic-validated final payload. |
| status | str | Input, errors, approval or report → interface. Human-readable terminal status. |

## Checkpoints, memory and replay

Each UI session owns an InMemoryStore, a random user namespace, and the active graph/config. Each new request receives a fresh UUID thread. A rerun reads the checkpoint snapshot. A form submission sends `Command(resume=value)` on that thread. The interrupt nodes contain no side effects before the pause. Clarity and planning happen in earlier nodes, so replay does not spend another model request to reconstruct a question. Checkpoint state survives Streamlit reruns within the connection. Process loss or a new browser session clears in-memory work.

The Store carries consented settings across completed runs. It is independent of the checkpointer, which stores a single thread's execution. The UI can delete the current user's settings.

## Parallelism and evidence integrity

`Send` passes only new ads and the approved plan to a worker. The default batch is 30 with a hard ceiling of 200. Each description is clipped to 1,800 characters for the model call. Workers return ID-keyed maps; merges are idempotent for posting evidence. The sample-size node runs after the fan-out barrier. Report validation checks every insight's support count, denominator and referenced IDs. Numeric values are computed once from posting-level observations. The editorial model can select only supplied titles and observed lead skills.

See [graph implementation](../talentscout/graph.py), [schemas](../talentscout/models.py) and [graph tests](../tests/test_graph.py).

import json
import os
import uuid

import pandas as pd
import streamlit as st
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from talentscout.graph import build, config, inputs
from talentscout.jobs import ProviderError
from talentscout.models import CURRENCIES, LiveCredentials, Plan
from talentscout.report import markdown

st.set_page_config(page_title="TalentScout AI", page_icon="◉", layout="wide")
session = st.session_state
if "store" not in session:
    session.store = InMemoryStore()
    session.user = uuid.uuid4().hex
    session.events = []


def advance(value):
    with st.status("Running the research graph", expanded=False) as progress:
        for update in session.graph.stream(value, session.cfg, stream_mode="updates"):
            for node, delta in update.items():
                if node != "__interrupt__":
                    entry = node.replace("_", " ").capitalize()
                    if isinstance(delta, dict) and "raw" in delta:
                        entry += f" · {delta['raw']} retrieved"
                    session.events.append(entry)
                    progress.write(entry)
        progress.update(label="Graph checkpoint saved", state="complete")
    snapshot = session.graph.get_state(session.cfg)
    if not snapshot.interrupts:
        session.finished = snapshot.values
        session.pop("graph", None)
        session.pop("cfg", None)


def clear_preferences():
    session.store.delete(("preferences", session.user), "settings")
    for key in ("report_currency", "target_postings", "work_arrangement"):
        session.pop(key, None)


st.title("TalentScout AI")
st.caption("Evidence-Backed Talent Market Intelligence")
with st.sidebar:
    st.header("Research settings")
    live_allowed = os.getenv("ENABLE_LIVE_UI", "false").lower() == "true"
    mode = st.radio("Data source", ["Demo", "Live"])
    item = session.store.get(("preferences", session.user), "settings")
    defaults = item.value if item else {}
    currencies = ["Local currency", *sorted(set(CURRENCIES.values()))]
    currency = st.selectbox(
        "Reporting currency",
        currencies,
        index=currencies.index(defaults.get("currency") or "Local currency"),
        key="report_currency",
    )
    target = st.number_input(
        "Target postings",
        1,
        300,
        max(1, min(300, int(defaults.get("target", os.getenv("TARGET_POSTINGS", "50"))))),
        key="target_postings",
    )
    seniority = st.text_input("Seniority (optional)")
    arrangement = st.text_input(
        "Work arrangement (optional)", value=defaults.get("arrangement", ""), key="work_arrangement"
    )
    approval = st.checkbox(
        "Review search plan", value=os.getenv("ENABLE_PLAN_APPROVAL", "false").lower() == "true"
    )
    remember = st.checkbox("Remember these preferences")
    st.button("Clear saved preferences", on_click=clear_preferences)
if mode == "Demo":
    st.info("Demo mode — synthetic fixture data, not live market evidence.")
examples = [
    "Data Analyst, Bangalore",
    "Engineer, Texas",
    "Senior Backend Engineer, London",
    "Machine Learning Engineer, New York",
]


def use_example():
    session.request_text = session.example


st.selectbox("Example request", examples, key="example", on_change=use_example)
request = st.text_area("Hiring request", key="request_text", value=examples[0], max_chars=2000)


def start_analysis(credentials=None):
    try:
        demo = mode == "Demo"
        prefs = {
            "target": target,
            "currency": None if currency == "Local currency" else currency,
            "seniority": seniority,
            "arrangement": arrangement,
        }
        state = inputs(request, demo, session.user, prefs, approval, remember)
        session.graph = build(demo, session.store, credentials=credentials)
        session.cfg = config(state)
        session.pop("finished", None)
        session.events = []
        advance(state)
    except (ProviderError, ValueError, ImportError) as e:
        st.error(str(e))


def visitor_live_form():
    with st.form("live-credentials", clear_on_submit=True):
        st.caption("Use your own Gemini and Adzuna credentials for this search.")
        google_key = st.text_input("Gemini API key", type="password", max_chars=512)
        adzuna_id = st.text_input("Adzuna application ID", type="password", max_chars=128)
        adzuna_key = st.text_input("Adzuna application key", type="password", max_chars=512)
        if st.form_submit_button("Start analysis", type="primary"):
            values = (google_key.strip(), adzuna_id.strip(), adzuna_key.strip())
            if not all(values):
                st.error("Enter all three provider credentials to run a live search.")
            else:
                start_analysis(
                    LiveCredentials(
                        google_api_key=values[0], adzuna_app_id=values[1], adzuna_app_key=values[2]
                    )
                )


if mode == "Live" and not live_allowed:
    visitor_live_form()
elif st.button("Start analysis", type="primary"):
    start_analysis()

snap = session.graph.get_state(session.cfg) if "cfg" in session else None
r = snap.values if snap else session.get("finished")
if r is None:
    st.stop()
if snap and snap.interrupts:
    pause = snap.interrupts[0].value
    with st.form(f"pause-{r['run_id']}-{len(r['answers'])}-{pause['kind']}"):
        if pause["kind"] == "clarification":
            st.subheader("Clarify the hiring request")
            for q in pause["questions"]:
                st.write(q)
            value = st.text_area("Your answer")
        else:
            st.subheader("Review the search plan")
            value = st.text_area(
                "Editable search plan", json.dumps(pause["plan"], indent=2), height=290
            )
        submit = st.form_submit_button("Resume analysis")
        cancel = pause["kind"] == "approval" and st.form_submit_button("Cancel search")
        if submit or cancel:
            try:
                if cancel:
                    value = "cancel"
                elif pause["kind"] == "approval":
                    value = Plan.model_validate_json(value).model_dump()
                advance(Command(resume=value))
                st.rerun()
            except ValueError:
                st.error("Check the edited plan fields and allowed ranges.")
    if pause["kind"] == "clarification" and st.button("Cancel search"):
        session.pop("graph", None)
        session.pop("cfg", None)
        st.rerun()
if r.get("brief"):
    b = r["brief"]
    st.divider()
    if r["status"] != "Complete":
        st.error(r["status"])
    st.header(b["recommendations"]["title"])
    st.caption(b["notes"]["source"] + " · " + b["notes"]["plan"]["location"])
    if not r["demo"]:
        st.markdown("Source: [The Adzuna API](https://www.adzuna.co.uk)")
    st.write(b["summary"])
    d, c = b["demand"], b["compensation"]
    cols = st.columns(5)
    for col, label, value in zip(
        cols,
        [
            "Relevant postings",
            "Analyzed postings",
            "Hiring employers",
            "Median annual pay",
            "Pay disclosure",
        ],
        [
            d["relevant"],
            d["analyzed"],
            d["employers"],
            f"{c['currency']} {c['median']:,.0f}" if c["median"] is not None else "Unavailable",
            f"{c['disclosure_pct']}%" if c["disclosure_pct"] is not None else "Unavailable",
        ],
    ):
        col.metric(label, value)
    overview, evidence, execution = st.tabs(
        ["Market brief", "Evidence explorer", "Execution details"]
    )
    with overview:
        st.subheader(b["outlook"])
        st.caption(b.get("outlook_confidence", "Low") + " outlook confidence")
        st.write(b["reason"])
        cols = st.columns(2)
        for col, title, data in [
            (cols[0], "Top employers", d["top_employers"]),
            (cols[1], "Most requested skills", {i["finding"]: i["support"] for i in b["skills"]}),
        ]:
            col.markdown("#### " + title)
            if data:
                col.bar_chart(pd.Series(data, name="Postings"), horizontal=True)
        st.markdown("#### Posting recency")
        st.bar_chart(pd.Series({k + " days": v for k, v in d["recency"].items()}, name="Postings"))
        values = [
            e["annual_midpoint"] for e in b["evidence"].values() if e["annual_midpoint"] is not None
        ]
        if values:
            st.markdown("#### Annual pay distribution · " + c["currency"])
            bins = pd.Series(values).value_counts(bins=min(8, len(set(values))), sort=False)
            bins.index = bins.index.astype(str)
            st.bar_chart(bins)
        for i in b["insights"]:
            st.write(f"**{i['confidence']}** · {i['finding']} ({i['support']}/{i['denominator']})")
        st.markdown("#### Hiring recommendations")
        st.write(b["recommendations"])
        for note in b["limitations"]:
            st.caption(note)
    with evidence:
        query = st.text_input("Filter evidence by title, employer or skill").casefold()
        insights = b["insights"] + b["skills"]
        which = st.selectbox(
            "Evidence supporting", ["All postings"] + [i["finding"] for i in insights]
        )
        ids = (
            set(b["evidence"])
            if which == "All postings"
            else set(next(i["ids"] for i in insights if i["finding"] == which))
        )
        rows = [e for k, e in b["evidence"].items() if k in ids and query in str(e).casefold()]
        if r["demo"]:
            st.dataframe(rows, hide_index=True)
            st.download_button(
                "Download fixture CSV",
                pd.DataFrame(rows).to_csv(index=False),
                "postings.csv",
                "text/csv",
            )
        else:
            for e in rows:
                with st.expander(e["title"] + " · " + str(e["employer"] or "Employer unavailable")):
                    st.markdown(
                        '<a href="https://www.adzuna.co.uk" style="display:inline-block;min-width:116px;min-height:23px;font-size:24px">Adzuna</a>',
                        unsafe_allow_html=True,
                    )
                    st.write(
                        {
                            k: v
                            for k, v in e.items()
                            if not (e["predicted"] is not False and k in ("low", "high"))
                        }
                    )
                    if e["url"]:
                        st.link_button("Open source advert", e["url"])
    with execution:
        st.write("Graph events", session.events)
        st.write("Broadening attempts", r["retry"])
        st.write(
            "Model requests",
            b["notes"]["model_calls"],
            "of",
            int(os.getenv("MAX_LLM_CALLS_PER_RUN", "25")),
            "configured per live run",
        )
        st.write("Jobs tool calls", len(r["history"]))
        st.json(b["notes"], expanded=False)
    for warning in dict.fromkeys(b["notes"]["warnings"]):
        st.warning(warning)
    cols = st.columns(2)
    cols[0].download_button(
        "Download JSON brief",
        json.dumps(b, ensure_ascii=False, indent=2),
        "brief.json",
        "application/json",
    )
    cols[1].download_button("Download Markdown brief", markdown(b), "brief.md", "text/markdown")
elif not snap or not snap.interrupts:
    st.warning(r["status"])
    for msg in r["warnings"]:
        st.write(msg)

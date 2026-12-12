"""Streamlit interface. Run from the project root: streamlit run app.py"""

from contextlib import closing
from pathlib import Path

import streamlit as st

from src.agent import run_agent
from src.db import connect_readonly, report_dates
from src.extract import make_client
from src.report import criteria, export_markdown, fund_name_html, ranked_table
from src.runs import (
    DECISIONS,
    get_validations,
    init_runs_db,
    list_runs,
    load_run,
    save_run,
    save_validation,
)

DB_PATH = Path("data/operf.db")
RUNS_DB_PATH = Path("data/runs.db")
INDICATIVE_COST = "about $0.10"

st.set_page_config(page_title="Secondaries origination agent", layout="wide")

# SQLite connections belong to one thread: open them for this rerun only.
conn = connect_readonly(DB_PATH)  # read-only
runs_conn = init_runs_db(RUNS_DB_PATH)  # writable


def _save(run_id: str, fund_key: str) -> None:
    """Widget callback: store the decision and note of one fund.

    Callbacks run before the next rerun, so they open their own connection.
    """
    with closing(init_runs_db(RUNS_DB_PATH)) as callback_conn:
        save_validation(
            callback_conn, run_id, fund_key,
            st.session_state[f"decision_{run_id}_{fund_key}"],
            st.session_state[f"note_{run_id}_{fund_key}"],
        )


def _select_past_run() -> None:
    st.session_state.run_id = st.session_state.past_run


# Sidebar: report date and past runs
dates = report_dates(conn)
as_of = st.sidebar.selectbox("Report date", dates, index=0)
runs = {r["run_id"]: r for r in list_runs(runs_conn)}
st.sidebar.selectbox(
    "Past runs",
    [None, *runs],
    format_func=lambda rid: "-" if rid is None else
    f"{runs[rid]['started_at'][:16]} | {runs[rid]['status']} | {runs[rid]['mandate_text'][:40]}",
    key="past_run",
    on_change=_select_past_run,
)

# Main: new run
st.title("Secondaries origination agent")
mandate_text = st.text_area("Buyer mandate", height=120)
st.caption(f"Each run calls Claude: indicative cost {INDICATIVE_COST}.")
if st.button("Run", type="primary"):
    if not mandate_text.strip():
        st.warning("Enter a mandate first.")
    else:
        with st.spinner("Running the agent..."):
            run = run_agent(mandate_text, make_client(), conn, as_of=as_of)
            save_run(runs_conn, run)
        st.session_state.run_id = run.run_id

# Current run
run_id = st.session_state.get("run_id")
if run_id:
    run = load_run(runs_conn, run_id)
    validations = get_validations(runs_conn, run_id)

    no_criteria = run.status == "no_criteria"
    if no_criteria:
        st.info(run.answer)
    else:
        status_box = {"ok": st.success, "max_steps": st.warning, "error": st.error}[run.status]
        status_box(f"Status: {run.status}" + (f" - {run.error}" if run.error else ""))
    cols = st.columns(5)
    cols[0].metric("Model calls", run.n_model_calls)
    cols[1].metric("Tool calls", len(run.steps))
    cols[2].metric("Tokens in / out", f"{run.input_tokens} / {run.output_tokens}")
    cols[3].metric("Cost", "n/a" if run.cost_usd is None else f"${run.cost_usd:.4f}")
    cols[4].metric("Duration", f"{run.duration_s:.1f} s")
    st.caption(f"Run {run.run_id} | report date {run.as_of} | model {run.model}")

    applied, not_applied = criteria(run.mandate)
    left, right = st.columns(2)
    left.markdown("**Criteria applied**")
    left.markdown("\n".join(f"- {c}" for c in applied) or "none")
    right.markdown("**Criteria not applied**")
    for c in not_applied:
        right.warning(c)
    if not not_applied:
        right.markdown("none")

    # No search ran: no ranked table and no validation widgets.
    rows = [] if no_criteria else ranked_table(run)
    if not no_criteria:
        st.subheader("Ranked funds")
        if not rows:
            st.info("No scored fund in this run.")
    for r in rows:
        key = r["fund_key"]
        saved = validations.get(key, {"decision": "undecided", "note": ""})
        name = fund_name_html(r["fund_name"], r["corrected_fields"])  # escaped
        c1, c2, c3 = st.columns([5, 2, 3])
        c1.markdown(f"**{r['rank']}. {name}**", unsafe_allow_html=True)
        nav = f"{r['nav_musd']:.1f}" if r["nav_musd"] is not None else "n/a"
        c1.caption(
            f"{r['manager'] or ''} | vintage {r['vintage']} | NAV ${nav}M | "
            f"TVPI {r['tvpi_computed']} | score {r['score']:.2f} | "
            f"{r['source_file']} p.{r['source_page']}"
        )
        c1.caption("; ".join(r["reasons"]))
        c2.selectbox(
            "Decision", DECISIONS, index=DECISIONS.index(saved["decision"]),
            key=f"decision_{run_id}_{key}", on_change=_save, args=(run_id, key),
        )
        c3.text_input(
            "Note", value=saved["note"],
            key=f"note_{run_id}_{key}", on_change=_save, args=(run_id, key),
        )

    if not no_criteria:  # the info box already shows the answer
        st.subheader("Agent answer")
        st.markdown(run.answer or "_No answer._")

    with st.expander("Trace", expanded=False):
        for i, step in enumerate(run.steps, 1):
            st.markdown(f"**{i}. {step.name}** ({step.duration_s:.2f} s)")
            st.json(step.input, expanded=False)
            if step.error:
                st.error(step.error)
            else:
                st.json(step.output, expanded=False)

    st.download_button(
        "Download shortlist (Markdown)",
        export_markdown(run, get_validations(runs_conn, run_id)),
        file_name=f"shortlist_{run_id[:8]}.md",
        mime="text/markdown",
    )

conn.close()
runs_conn.close()

"""Streamlit interface. Run from the project root: streamlit run app.py"""

from contextlib import closing
from pathlib import Path

import streamlit as st

from src.agent import run_agent
from src.db import connect_readonly, read_other_holdings, report_dates
from src.extract import make_client
from src.report import (
    DECISION_LABELS,
    changed_validations,
    coverage,
    criteria,
    export_markdown,
    global_note,
    held_by_line,
    plain,
    ranked_table,
    shortlist_rows,
    split_reasons,
)
from src.runs import (
    get_validations,
    init_runs_db,
    list_runs,
    load_run,
    save_run,
    save_validation,
)

DB_PATH = Path("data/portfolio.db")
RUNS_DB_PATH = Path("data/runs.db")

st.set_page_config(page_title="Secondaries origination agent", layout="wide")
# Narrower side margins, to leave more room for the shortlist table.
st.html("<style>.stMainBlockContainer {padding-left: 2rem; padding-right: 2rem;}</style>")

# SQLite connections belong to one thread: open them for this rerun only.
conn = connect_readonly(DB_PATH)  # read-only
runs_conn = init_runs_db(RUNS_DB_PATH)  # writable


def _save_edits(run_id: str, fund_keys: list[str]) -> None:
    """Table callback: store the decision and note of the rows that changed.

    Callbacks run before the next rerun, so they open their own connection.
    """
    edited_rows = st.session_state[f"shortlist_{run_id}"]["edited_rows"]
    with closing(init_runs_db(RUNS_DB_PATH)) as callback_conn:
        saved = get_validations(callback_conn, run_id)
        for fund_key, decision, note in changed_validations(fund_keys, edited_rows, saved):
            save_validation(callback_conn, run_id, fund_key, decision, note)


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
run_clicked = st.button("Run", type="primary")
st.caption(plain("About $0.05 per run"))
if run_clicked:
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

    # No search ran for no_criteria: no ranked table and no analyst notes.
    no_criteria = run.status == "no_criteria"
    if no_criteria:
        st.info(plain(run.answer))
    elif run.status != "ok":
        status_box = {"max_steps": st.warning, "error": st.error}[run.status]
        status_box(plain(f"Status: {run.status}" + (f" - {run.error}" if run.error else "")))

    # Summary
    rows = [] if no_criteria else ranked_table(run)
    if not no_criteria:
        st.subheader(f"{coverage(run)} · report {run.as_of}")
    applied, not_applied = criteria(run.mandate)
    st.markdown(plain(f"**Criteria applied:** {' · '.join(applied) or 'none'}"))
    if note := global_note(run.mandate):
        st.markdown(note)
    if not_applied:
        st.warning(plain(f"**Not applied:** {' · '.join(not_applied)}"))
    shared, _ = split_reasons(rows)
    if shared:
        st.markdown(plain(f"**Context for all funds:** {'; '.join(shared)}"))

    # Shortlist
    # Looked up now, not saved with the run: the current matches also apply to old runs.
    holdings = read_other_holdings(conn, run.as_of) if rows else []
    if rows:
        table = shortlist_rows(rows, validations, holdings)
        if line := held_by_line(rows, holdings, run.as_of, marker=True):
            st.caption(plain(line))
        st.caption("Double-click a Decision or Note cell to edit. Changes are saved automatically.")
        st.data_editor(
            table,
            key=f"shortlist_{run_id}",
            on_change=_save_edits,
            args=(run_id, [r["fund_key"] for r in rows]),
            hide_index=True,
            width="stretch",
            disabled=[c for c in table[0] if c not in ("Decision", "Note")],
            # Widths keep Decision and Note on screen on a laptop.
            column_config={
                "#": st.column_config.NumberColumn(width=30),
                "Fund": st.column_config.TextColumn(width=170),
                "Region": st.column_config.TextColumn(width=98),
                "Strategy": st.column_config.TextColumn(width=135),
                "Vintage": st.column_config.NumberColumn(width=62, format="%d"),
                "NAV $M": st.column_config.NumberColumn(width=62, format="%.1f"),
                "Also held by": st.column_config.TextColumn(
                    width=100, help="Other LP and its NAV in $M. * parallel vehicle"),
                "TVPI": st.column_config.NumberColumn(
                    width=55, format="%.2fx", help="Computed: (distributed + NAV) / contributed"),
                "Score": st.column_config.NumberColumn(
                    width=55, format="%.2f", help="Likelihood of a sale, 0 to 1. Not a valuation."),
                "Why": st.column_config.TextColumn(width=92),
                "Source": st.column_config.TextColumn(
                    width=88, help="Quarter and page of the OPERF report (operf_pe_<quarter>.pdf)"),
                "Decision": st.column_config.SelectboxColumn(
                    "Decision ▾", width=105, help="Double-click to choose keep or drop",
                    options=list(DECISION_LABELS.values()), required=True),
                "Note": st.column_config.TextColumn("Note ✎", help="Double-click to add a note"),
            },
        )
    elif not no_criteria:
        st.info("No ranked fund in this run.")

    if not no_criteria:
        st.subheader("Analyst notes")
        st.markdown(plain(run.answer) or "_No answer._")

    with st.expander("Under the hood", expanded=False):
        cost = "n/a" if run.cost_usd is None else f"${run.cost_usd:.4f}"
        st.markdown(plain(
            f"Status {run.status} · {run.model} · {run.n_model_calls} model calls · "
            f"{len(run.steps)} tool calls · {run.input_tokens:,} tokens in / "
            f"{run.output_tokens:,} out · cost {cost} · {run.duration_s:.1f} s"
        ))
        st.caption(f"Run {run.run_id}")
        for i, step in enumerate(run.steps, 1):
            st.markdown(f"**{i}. {step.name}** ({step.duration_s:.2f} s)")
            st.json(step.input, expanded=False)
            if step.error:
                st.error(plain(step.error))
            else:
                st.json(step.output, expanded=False)

    st.download_button(
        "Download shortlist (Markdown)",
        export_markdown(run, get_validations(runs_conn, run_id), holdings),
        file_name=f"shortlist_{run_id[:8]}.md",
        mime="text/markdown",
    )

conn.close()
runs_conn.close()

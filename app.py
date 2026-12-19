"""Streamlit interface. Run from the project root: streamlit run app.py"""

from contextlib import closing
from pathlib import Path

import streamlit as st

from src.agent import run_agent
from src.db import connect_readonly, latest_lp_reports, read_holdings, report_dates
from src.extract import has_api_key, make_client
from src.ingest import publish_reports
from src.report import (
    APP_LP_DEFAULT,
    DECISION_LABELS,
    SOURCE_LABEL_RE,
    SUPPORTED,
    changed_validations,
    corrected_caption,
    coverage,
    criteria,
    export_markdown,
    global_note,
    holders_line,
    lp_choices,
    lp_lines,
    name_details,
    plain,
    position_key,
    ranked_table,
    shortlist_rows,
    split_reasons,
    tie_note,
)
from src.runs import (
    get_validations,
    init_runs_db,
    load_run,
    past_runs,
    runs_db_path,
    save_run,
    save_validation,
)

DB_PATH = Path("data/portfolio.db")
RUNS_DB_PATH = runs_db_path()
EXAMPLE_RUNS_PATH = Path("data/example_runs.db")  # read only, listed after the saved runs

st.set_page_config(page_title="Secondaries origination agent", layout="wide")
# Narrower side margins, to leave more room for the shortlist table.
st.html("<style>.stMainBlockContainer {padding-left: 2rem; padding-right: 2rem;}</style>")

@st.cache_resource  # once per server start
def _publish_reports() -> int:
    return publish_reports(Path("data/raw"), Path("static"))


_publish_reports()

# SQLite connections belong to one thread: open them for this rerun only.
conn = connect_readonly(DB_PATH)  # read-only
runs_conn = init_runs_db(RUNS_DB_PATH)  # writable


def _save_edits(run_id: str, keys: list[tuple[str, str]]) -> None:
    """Table callback: store the decision and note of the rows that changed.

    Callbacks run before the next rerun, so they open their own connection.
    """
    edited_rows = st.session_state[f"shortlist_{run_id}"]["edited_rows"]
    with closing(init_runs_db(RUNS_DB_PATH)) as callback_conn:
        saved = get_validations(callback_conn, run_id)
        for (lp, fund_key), decision, note in changed_validations(keys, edited_rows, saved):
            save_validation(callback_conn, run_id, lp, fund_key, decision, note)


def _select_past_run() -> None:
    st.session_state.run_id = st.session_state.past_run


# Sidebar: report date, LPs to rank and past runs
dates = report_dates(conn)
as_of = st.sidebar.selectbox("As of", dates, index=0)
lp_reports = {"OPERF": as_of, **latest_lp_reports(conn, as_of)}
LP_CHOICES = lp_choices(list(lp_reports))
lps = LP_CHOICES[st.sidebar.radio(
    "Positions to rank", LP_CHOICES, index=list(LP_CHOICES).index(APP_LP_DEFAULT), horizontal=True,
    help="For a new run. Each LP is scored on its own portfolio; its private equity allocation "
         "is shown as context, not used in the score. Broad mandates can fill the top 10 with "
         "one LP: choose an LP to see its own best positions.",
)]
for lp in lps:
    if lp_reports[lp] is None:
        st.sidebar.warning(f"No {lp} report on or before {as_of}.")
listed, examples_conn = past_runs(runs_conn, EXAMPLE_RUNS_PATH)
runs = {r["run_id"]: r for r in listed}
st.sidebar.selectbox(
    "Past runs",
    [None, *runs],
    format_func=lambda rid: "-" if rid is None else
    ("Example | " if runs[rid].get("example") else "")
    # To the second: Streamlit confuses two options with the same label.
    + f"{runs[rid]['started_at'][:19]} | {runs[rid]['status']} | "
    f"{runs[rid]['mandate_text'][:40]}",
    key="past_run",
    on_change=_select_past_run,
)
if examples_conn:
    st.sidebar.caption("Runs marked Example ship with the code; they open read-only.")

# Main: new run
st.title("Secondaries origination agent")
mandate_text = st.text_area("Buyer mandate", height=120)
st.caption(SUPPORTED)
key_set = has_api_key()
run_clicked = st.button("Run", type="primary", disabled=not key_set)
if key_set:
    st.caption(plain("About $0.04 to $0.08 per run"))
else:
    st.info("A new mandate needs ANTHROPIC_API_KEY, in the environment or in a .env file. "
            "The example runs under Past runs need no key.")
if run_clicked:
    if not mandate_text.strip():
        st.warning("Enter a mandate first.")
    else:
        with st.spinner("Running the agent..."):
            run = run_agent(mandate_text, make_client(), conn, as_of=as_of, lps=lps)
            save_run(runs_conn, run)
        st.session_state.run_id = run.run_id

# Current run
run_id = st.session_state.get("run_id")
is_example = bool(run_id and runs.get(run_id, {}).get("example"))
if run_id:
    source_conn = examples_conn if is_example else runs_conn
    run = load_run(source_conn, run_id)
    validations = get_validations(source_conn, run_id)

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
    applied, not_applied = criteria(run.mandate, name_details(run))
    if applied or not no_criteria:
        st.markdown(plain(f"**Criteria applied:** {' · '.join(applied) or 'none'}"))
    if note := global_note(run.mandate):
        st.markdown(note)
    if not_applied and not no_criteria:  # the no_criteria message already lists them
        st.warning(plain(f"**Not applied:** {' · '.join(not_applied)}"))
    for line in lp_lines(run):
        st.markdown(plain(line))
    shared, _ = split_reasons(rows)
    if shared:
        st.markdown(plain(f"**Context for all funds:** {'; '.join(shared)}"))

    # Shortlist
    # Looked up now, not saved with the run: the current matches also apply to old runs.
    holdings = read_holdings(conn, run.as_of) if rows else []
    if rows:
        table = shortlist_rows(rows, validations, holdings)
        if line := holders_line(rows, holdings, run.as_of, marker=True):
            st.caption(plain(line))
        if line := corrected_caption(rows):
            st.caption(line)
        if line := tie_note(rows):
            st.caption(line)
        st.caption("Example run: decisions and notes are not saved." if is_example else
                   "Double-click a Decision or Note cell to edit. Changes are saved automatically.")
        st.data_editor(
            table,
            key=f"shortlist_{run_id}",
            on_change=_save_edits,
            args=(run_id, [position_key(r) for r in rows]),
            hide_index=True,
            width="stretch",
            disabled=True if is_example else [c for c in table[0] if c not in ("Decision", "Note")],
            # Widths keep Decision and Note on screen on a laptop.
            column_config={
                "#": st.column_config.NumberColumn(width=30),
                "Fund": st.column_config.TextColumn(width=164),
                "LP": st.column_config.TextColumn(width=54, help="Holder of the position"),
                "Region": st.column_config.TextColumn(width=78),
                "Strategy": st.column_config.TextColumn(width=105),
                "Vint.": st.column_config.NumberColumn(
                    width=46, format="%d", help="Vintage. For a fund only WSIB holds: year of its "
                    "first investment, which can be a year later"),
                "NAV $M": st.column_config.NumberColumn(width=62, format="%.1f"),
                "Other holders": st.column_config.TextColumn(
                    width=100, help="Other LP holding the same fund and its NAV in $M. "
                    "* parallel vehicle"),
                "TVPI": st.column_config.NumberColumn(
                    width=50, format="%.2fx", help="Computed: (distributed + NAV) / contributed"),
                "Score": st.column_config.NumberColumn(
                    width=52, format="%.2f", help="Likelihood of a sale, 0 to 1. Not a valuation."),
                "Score reasons": st.column_config.TextColumn(
                    width=132, help="Reasons behind the score for this position: fund age, no "
                    "later fund of the series. Reasons shared by all positions are on the "
                    "context line above. No successor: the LP holds no later fund of the series. "
                    "It may have stopped investing with this manager, which can make a sale more "
                    "likely; the reports don't say why."),
                "Source": st.column_config.LinkColumn(
                    width=68, display_text=SOURCE_LABEL_RE,
                    help="Report and page of this LP's position (OPERF or WSIB PDF); click to "
                    "open it."),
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
            f"Status {run.status} · {run.model} · "
            f"{run.mandate_prompt}, {run.agent_prompt} · "
            f"{run.n_model_calls} model calls · "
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
        export_markdown(run, get_validations(source_conn, run_id), holdings),
        file_name=f"shortlist_{run_id[:8]}.md",
        mime="text/markdown",
    )

conn.close()
runs_conn.close()
if examples_conn:
    examples_conn.close()

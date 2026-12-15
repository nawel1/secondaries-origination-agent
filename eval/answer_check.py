"""Check the analyst notes of saved runs against the ranking and the tool results they used.

Run from the project root:
    python -m eval.answer_check --runs-db PATH [--agent-prompt agent_v5]
No API call. Errors are certain: the figure, date or citation is not in what the model was given.
The other findings need a reader: a comparison or a group statement can be right or wrong.
"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from eval.cost_latency import load_runs
from src.agent import AgentRun
from src.db import connect_readonly
from src.matching import name_tokens
from src.runs import load_run

RUNS_DB_PATH = Path("data/runs.db")
OUT_PATH = Path("eval/results/answer_check.md")

ERRORS = {
    "figure not in the data": "No fund, allocation or criterion given to the model has it.",
    "percentage not in the data": "Calculated by the model.",
    "date not in the data": "",
    "citation of another fund": "That page is not the source of a fund named in the passage.",
    "allocation cited to a report": "The fund reports do not give the allocation.",
    "internal field name": "",
}
TO_READ = {
    "figure of another fund": "It exists, but for a fund not named in the passage.",
    "comparison or group statement": "Oldest, largest, a range of ages, the strength of a signal.",
    "decision of the LP": "Fine when the sentence denies it.",
}

REPORT = r"(?:operf_pe|wsib)_\d{4}Q\d(?:\.pdf)?"
PAGES = r"(?:p\.|pp\.|pages?)\s*\d+(?:\s*(?:,|and|to|–|-)\s*(?:p\.\s*)?\d+)*"
CITATION_RE = re.compile(
    r"((?:operf_pe|wsib)_\d{4}Q\d\.pdf)[`*]*[,;:]?\s*\(?(?:p\.|pp\.|pages?)\s*(\d+)")
DATE_RE = re.compile(r"\b20\d\d-\d\d-\d\d\b")
_MONTHS = ("January|February|March|April|May|June|July|August|September|October|November|"
           "December")
# "31 March 2021", "March 31, 2021" or "March 2021".
WORD_DATE_RE = re.compile(
    rf"\b(?:(\d{{1,2}}) )?({_MONTHS}) (?:(\d{{1,2}}), )?(20\d\d)\b")
# Both allocation figures, then a report file with no other figure in between.
ALLOCATION_RE = re.compile(
    rf"\d+\.\d%[^.%\n]*\d+\.\d%[^.%$\d\n]{{0,60}}?({REPORT})")
FIGURE_RE = re.compile(r"(?<![\w.])\$?(\d[\d,]*(?:\.\d+)?)(?![\d])")
FIELD_RE = re.compile(r"\b[a-z]+(?:_[a-z]+)*_(?:computed|signal|source|as_of|musd|pct|date)\b")
COMPARISON_RE = re.compile(
    r"\b(?:oldest|youngest|newest|largest|smallest|biggest|highest(?!-ranked)|lowest(?!-ranked)|most distribut\w+"
    r"|earlier[\w ,-]*vintage|full strength|maximum|(?:at least|more than|less than) \d+ years"
    r"|\d+ to \d+ years|half|twice|double)\b", re.IGNORECASE)
DECISION_RE = re.compile(
    r"\b(?:declin\w+|stopped investing|decided|chose|chosen|re-?up\w*)\b", re.IGNORECASE)
# Words too common in fund names to tell which fund a passage is about.
COMMON = {"fund", "funds", "partners", "capital", "lp", "equity", "private", "investment",
          "investments", "partnership", "investors", "of", "the", "and", "a", "international",
          "growth", "global", "co", "series", "group", "management", "credit", "opportunities"}


class Fund(NamedTuple):
    words: frozenset[str]  # distinctive words of its name and manager: one is enough
    full_name: frozenset[str]  # all its words, for a name made of common words
    name: str
    values: tuple[float, ...]
    source: tuple[str, str]  # file, page


class Finding(NamedTuple):
    kind: str
    value: str
    text: str


def _words(name: str) -> frozenset[str]:
    return frozenset(w for w in name_tokens(name) if not w.isdigit() and len(w) > 1) - COMMON


def _is_named(fund: Fund, words: set[str]) -> bool:
    return bool(fund.words & words) or (not fund.words and fund.full_name <= words)


def known_funds(run: AgentRun) -> list[Fund]:
    """Every fund of the ranking and of the manager histories, with its figures."""
    funds = []
    ranking = run.steps[0].output
    for rank, f in enumerate(ranking["funds"], 1):
        values = [f.get(k) for k in (
            "vintage", "nav_musd", "tvpi_computed", "score", "commitment_musd",
            "contributed_musd", "distributed_musd", "age_signal", "non_reup_signal")]
        funds.append(Fund(
            _words(f["fund_name"]) | _words(f["manager"] or ""),
            frozenset(name_tokens(f["fund_name"])), f["fund_name"],
            (*(v for v in values if v is not None), rank, run.as_of.year - f["vintage"]),
            (f["source_file"], str(f["source_page"]))))
    for step in run.steps[1:]:
        for f in (step.output or {}).get("funds", []):
            values = (f["vintage"], f["latest_nav_musd"], f["series_number"])
            funds.append(Fund(
                _words(f["fund_name"]) | _words(step.output["manager"]),
                frozenset(name_tokens(f["fund_name"])), f["fund_name"],
                tuple(v for v in values if v is not None),
                (f["source_file"], str(f["source_page"]))))
    return funds


def common_values(run: AgentRun) -> list[float]:
    """Figures that belong to no fund: allocations, counts, criteria of the mandate."""
    ranking, values = run.steps[0].output, []
    for lp in ranking.get("lps", []):
        values += [v for v in lp.values() if isinstance(v, int | float)]
        values += map(float, re.findall(r"\d+(?:\.\d+)?", lp.get("pe_target_note") or ""))
    for reason in (r for f in ranking["funds"] for r in f["reasons"] if "allocation" in r):
        values += map(float, re.findall(r"\d+(?:\.\d+)?", reason))
    values += [v for v in run.mandate.model_dump().values() if isinstance(v, int | float)]
    values += [float(n.replace(",", "")) for n in FIGURE_RE.findall(run.mandate_text)]
    return [*values, ranking["total_candidates"], len(ranking["funds"])]


def _word_date(match: re.Match) -> str:
    """"31 March 2021" -> "2021-03-31", "March 2021" -> "2021-03"."""
    month = _MONTHS.split("|").index(match[2]) + 1
    day = match[1] or match[3]
    return f"{match[4]}-{month:02}" + (f"-{int(day):02}" if day else "")


def _matches(text: str, values) -> bool:
    """The figure is one of the values, at the precision it is written with (also in $bn).
    A negative figure ("-0.4") is rounded as the value is (-0.446735)."""
    figure = float(text.replace(",", ""))
    decimals = len(text.split(".")[1]) if "." in text else 0
    return any(round(v + 1e-9, decimals) == figure
               or (v >= 1000 and round(v / 1000, decimals) == figure) for v in values)


def _sentence(text: str, start: int) -> str:
    """The sentence around a position, on one line."""
    ends = [m.end() for m in re.finditer(r"(?<!\bp)(?<!\bpp)[.!?:]\s|\n", text)]
    left = max((e for e in ends if e <= start), default=0)
    right = min((e for e in ends if e > start), default=len(text))
    return " ".join(text[left:right].split())


def check_answer(run: AgentRun) -> tuple[list[Finding], Counter]:
    """(findings, how many figures and citations were checked) for one run with a ranking."""
    funds, common = known_funds(run), common_values(run)
    common += [float(y) for f in funds for y in re.findall(r"20\d\d", f.source[0])]
    criteria = {str(v) for v in (run.mandate.age_min_years, run.mandate.age_max_years)}
    names = " ".join(f.name for f in funds)
    dates = set(DATE_RE.findall(json.dumps([s.output for s in run.steps])))
    findings, counts = [], Counter()
    heading: list[Fund] = []
    for passage in re.split(r"\n\s*\n|\n(?=\s*[-*#])", run.answer):
        words = set(name_tokens(passage))
        named = [f for f in funds if _is_named(f, words)]
        is_bullet = re.match(r"\s*[-*]\s(?!\*\*)", passage) is not None
        if named and not is_bullet:
            heading = named
        # A bullet is about the fund of its heading; a passage naming no fund is about them all.
        scope = named + heading if is_bullet else named or funds

        for m in CITATION_RE.finditer(passage):
            counts["citations"] += 1
            if not any(f.source[0] == m[1] and m[2] in f.source[1].split(", ") for f in scope):
                findings.append(Finding("citation of another fund", f"{m[1]} p.{m[2]}",
                                        _sentence(passage, m.start())))
        for m in ALLOCATION_RE.finditer(passage):
            findings.append(Finding("allocation cited to a report", m[1],
                                    _sentence(passage, m.start())))
        for m in DATE_RE.finditer(passage):
            if m[0] not in dates:
                findings.append(Finding("date not in the data", m[0],
                                        _sentence(passage, m.start())))
        for m in WORD_DATE_RE.finditer(passage):
            if not any(d.startswith(_word_date(m)) for d in dates):
                findings.append(Finding("date not in the data", m[0],
                                        _sentence(passage, m.start())))
        # Same length, so that positions stay valid.
        text = passage
        for pattern in (REPORT, PAGES, DATE_RE, WORD_DATE_RE):
            text = re.sub(pattern, lambda m: " " * len(m[0]), text)
        for m in FIGURE_RE.finditer(text):
            # "-$0.4M": a minus sign, not a hyphen between two figures ("$10-20M").
            sign = "-" if re.search(r"(?<![\w.])[-\u2212]$", text[:m.start()]) else ""
            figure = sign + m[1].rstrip(",")
            counts["figures"] += 1
            if _matches(figure, common) or re.search(rf"\b{re.escape(figure)}\b", names):
                continue
            if text[m.end():m.end() + 1] == "%":
                kind = "percentage not in the data"
            elif any(_matches(figure, f.values) for f in scope):
                continue
            elif any(_matches(figure, f.values) for f in funds):
                kind = "figure of another fund"
            else:
                kind = "figure not in the data"
            findings.append(Finding(kind, figure, _sentence(passage, m.start())))
        for kind, pattern in (("internal field name", FIELD_RE),
                              ("comparison or group statement", COMPARISON_RE),
                              ("decision of the LP", DECISION_RE)):
            findings += [Finding(kind, m[0], _sentence(passage, m.start()))
                         for m in pattern.finditer(text)
                         # "at least 10 years" only repeats a criterion of the buyer.
                         if not (years := re.findall(r"\d+", m[0])) or not criteria >= set(years)]
    return findings, counts


def render_markdown(checked: list[dict], runs_db: Path) -> str:
    """checked: {"group", "mandate", "findings", "counts"} of each run."""
    lines = ["# Check of the analyst notes", "",
             (f"Runs of {runs_db.as_posix()} with a ranking. Errors are certain. The rest is to "
              "be read: it can be right."), "",
             "| Runs | Answers | Figures | Citations | Errors | Answers with an error | To read |",
             "|---|---|---|---|---|---|---|"]
    groups = sorted({c["group"] for c in checked})
    for group in groups:
        rows = [c for c in checked if c["group"] == group]
        errors = [[f for f in c["findings"] if f.kind in ERRORS] for c in rows]
        lines.append(
            f"| {group} | {len(rows)} | {sum(c['counts']['figures'] for c in rows)} | "
            f"{sum(c['counts']['citations'] for c in rows)} | {sum(map(len, errors))} | "
            f"{sum(map(bool, errors))} | "
            f"{sum(f.kind in TO_READ for c in rows for f in c['findings'])} |")
    for title, kinds in (("Errors", ERRORS), ("To read", TO_READ)):
        lines += ["", f"## {title}"]
        for kind, meaning in kinds.items():
            found = [(c, f) for c in checked for f in c["findings"] if f.kind == kind]
            lines += ["", f"### {kind[0].upper()}{kind[1:]} ({len(found)})", ""]
            lines += [meaning, ""] if meaning else []
            if found:
                lines += ["| Runs | Mandate | Found | Sentence |", "|---|---|---|---|"]
            for c, f in found:
                cells = (c["group"], c["mandate"][:40], f.value, f.text[:300])
                lines.append("| " + " | ".join(x.replace("|", "\\|") for x in cells) + " |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs-db", type=Path, default=RUNS_DB_PATH)
    parser.add_argument("--agent-prompt",
                        help="Prompt of the runs saved before it was recorded, e.g. agent_v5.")
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args()

    conn = connect_readonly(args.runs_db)
    checked = []
    for row in load_runs(conn, agent_prompt=args.agent_prompt):
        run = load_run(conn, row["run_id"])
        # No model answer without a ranked fund; older runs have another ranking format.
        ranking = run.steps[0].output if run.steps else None
        if run.status != "ok" or not isinstance(ranking, dict) or not ranking.get("funds"):
            continue
        findings, counts = check_answer(run)
        checked.append({"group": row["group"], "mandate": run.mandate_text,
                        "findings": findings, "counts": counts})
    conn.close()
    report = render_markdown(checked, args.runs_db)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    print(report.split("\n## Errors")[0])
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()

"""Evaluate the sale score on real secondary sales.

For each sale date D (first_sold_as_of after the first report), rank the candidates of
the previous report P and look where the funds sold at D stood.

Run from the project root: python -m eval.score_eval
"""

import random
import sqlite3
import statistics
from datetime import date
from pathlib import Path

from src.db import connect_readonly, read_scoring_inputs, report_dates
from src.schemas import FundScore
from src.scoring import MIN_NAV_MUSD, score_funds

DB_PATH = Path("data/portfolio.db")
OUT_PATH = Path("eval/results/score_eval.md")
N_SHUFFLES = 10_000
SEED = 0


def percentile(rank: int, n: int) -> float:
    """Percentile rank of a 1-based rank among n: 0 = top, 1 = bottom."""
    return (rank - 1) / (n - 1) if n > 1 else 0.0


def oldest_first(scores: list[FundScore]) -> list[FundScore]:
    """Baseline ranking: vintage ascending, then larger NAV first."""
    return sorted(scores, key=lambda s: (s.vintage, -s.nav_musd, s.fund_key))


def _exclusion_reason(fund_key: str, positions: list[dict]) -> str:
    rows = [p for p in positions if p["fund_key"] == fund_key]
    if not rows:
        return "not in report at P"
    if all(p["sold_secondary"] for p in rows):
        return "already marked sold at P"
    nav = max(p["nav_musd"] for p in rows)
    return f"NAV {nav:.1f} < {MIN_NAV_MUSD}"


def evaluate_decision(
    prev: date, decision: date, scores: list[FundScore], positions: list[dict],
    sold: dict[str, str],
) -> dict:
    """Ranks at report `prev` of the funds sold at `decision`.

    scores: score_funds output at prev (best first). positions: all rows of that report.
    sold: {fund_key: fund_name} of the funds first reported sold at `decision`.
    """
    n = len(scores)
    by_score = {s.fund_key: i for i, s in enumerate(scores, 1)}
    by_age = {s.fund_key: i for i, s in enumerate(oldest_first(scores), 1)}
    positives = [
        {
            "fund_key": s.fund_key,
            "fund_name": s.fund_name,
            "score": s.score,
            "score_rank": by_score[s.fund_key],
            "score_pct": percentile(by_score[s.fund_key], n),
            "oldest_rank": by_age[s.fund_key],
            "oldest_pct": percentile(by_age[s.fund_key], n),
        }
        for s in scores
        if s.fund_key in sold
    ]
    excluded = [
        {"fund_key": k, "fund_name": name, "reason": _exclusion_reason(k, positions)}
        for k, name in sorted(sold.items())
        if k not in by_score
    ]
    return {"prev": prev, "decision": decision, "n_candidates": n,
            "positives": positives, "excluded": excluded}


def permutation_p_value(
    decisions: list[dict], n_shuffles: int = N_SHUFFLES, seed: int = SEED
) -> float | None:
    """Share of random within-date rankings whose pooled mean percentile is at least as
    good (as low) as the score's. None if there is no positive."""
    observed = [p["score_pct"] for d in decisions for p in d["positives"]]
    if not observed:
        return None
    target = statistics.fmean(observed)
    rng = random.Random(seed)
    groups = [(d["n_candidates"], len(d["positives"])) for d in decisions if d["positives"]]
    hits = 0
    for _ in range(n_shuffles):
        pcts = [
            percentile(rank, n)
            for n, k in groups
            for rank in rng.sample(range(1, n + 1), k)
        ]
        hits += statistics.fmean(pcts) <= target + 1e-12
    return hits / n_shuffles


def evaluate(conn: sqlite3.Connection) -> list[dict]:
    """One result per sale date after the first report."""
    dates = sorted(report_dates(conn))
    sold_by_date: dict[date, dict[str, str]] = {}
    for r in conn.execute(
        "SELECT fund_key, fund_name, first_sold_as_of FROM fund_latest "
        "WHERE first_sold_as_of > ?",
        (dates[0].isoformat(),),
    ):
        sold_by_date.setdefault(date.fromisoformat(r[2]), {})[r[0]] = r[1]

    decisions = []
    for decision in sorted(sold_by_date):
        prev = max(d for d in dates if d < decision)
        positions, profiles, allocation = read_scoring_inputs(conn, prev)
        scores = score_funds(prev, positions, profiles, allocation)
        decisions.append(
            evaluate_decision(prev, decision, scores, positions, sold_by_date[decision])
        )
    return decisions


def _pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def render_markdown(decisions: list[dict], p_value: float | None, n_shuffles: int) -> str:
    lines = [
        "# Sale score evaluation on real secondary sales",
        "",
        ("For each sale date D, candidates are ranked at the previous report P "
        "(same candidate rule as the score). Percentile 0% = top of the list, "
        "random = 50% expected. Ties in the score are broken by NAV (larger first)."),
        "",
    ]
    for d in decisions:
        lines += [
            f"## Sold at {d['decision']} (ranked at {d['prev']})",
            "",
            f"{d['n_candidates']} candidates, {len(d['positives'])} sold candidates.",
            "",
        ]
        if d["positives"]:
            lines += [
                "| Fund | Score | Score rank | Score pct | Oldest-first rank | Oldest-first pct |",
                "|---|---|---|---|---|---|",
            ]
            for p in d["positives"]:
                lines.append(
                    f"| {p['fund_name']} | {p['score']:.2f} | {p['score_rank']} | "
                    f"{_pct(p['score_pct'])} | {p['oldest_rank']} | {_pct(p['oldest_pct'])} |"
                )
            lines.append("")
        if d["excluded"]:
            lines.append("Sold but not candidates at P (not counted):")
            lines += [f"- {e['fund_name']}: {e['reason']}" for e in d["excluded"]]
            lines.append("")

    positives = [p for d in decisions for p in d["positives"]]
    lines.append("## Summary")
    lines.append("")
    if positives:
        score = [p["score_pct"] for p in positives]
        oldest = [p["oldest_pct"] for p in positives]
        n_excluded = sum(len(d["excluded"]) for d in decisions)
        lines.append(
            f"{len(decisions)} decisions, {len(positives)} sold candidates "
            f"({n_excluded} other sales excluded). "
            f"Mean / median percentile: score {_pct(statistics.fmean(score))} / "
            f"{_pct(statistics.median(score))}, oldest-first {_pct(statistics.fmean(oldest))} / "
            f"{_pct(statistics.median(oldest))}, random 50% / 50%. "
            f"Permutation p-value (score, {n_shuffles} shuffles within each date): "
            f"{p_value:.4f}."
        )
    else:
        lines.append(f"{len(decisions)} decisions, no sold candidate: nothing to evaluate.")
    return "\n".join(lines) + "\n"


def main() -> None:
    conn = connect_readonly(DB_PATH)
    decisions = evaluate(conn)
    conn.close()
    report = render_markdown(decisions, permutation_p_value(decisions), N_SHUFFLES)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()

"""Evaluate the sale score on real secondary sales.

For each sale date D (first_sold_as_of after the first report), rank the candidates of
the previous report P and look where the funds sold at D stood. The same positions are also
ranked by each signal alone and by simpler rules (ablation).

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


# Rankings compared in the ablation; ties are broken by NAV (larger first), as in the score.
VARIANTS = {
    "Full score": lambda s: (-s.score, -s.nav_musd, s.fund_key),
    "No successor only": lambda s: (-s.non_reup_signal, -s.nav_musd, s.fund_key),
    "Age only": lambda s: (-s.age_signal, -s.nav_musd, s.fund_key),
    "NAV only": lambda s: (-s.nav_musd, s.fund_key),
    "Oldest first": lambda s: (s.vintage, -s.nav_musd, s.fund_key),
}
SCORE_CONSTANTS = (
    "The score constants (weights 0.5 and 0.5, age signal from 5 to 12 years, NAV of at least $1M) "
    "were fixed in commit cc2d0de on 2026-12-04, a week before this evaluation existed (commit "
    "aec5e7b, 2026-12-11), and were not changed after it. One rule was refined the same day, 45 "
    "minutes before the evaluation was committed: a successor must have the same vehicle type "
    "(commit 8a4e94f). Git cannot show whether that rule was written with the evaluation in view."
)
CANNOT_TEST = [
    ("Anything constant for one LP at one date, such as its private equity allocation: every "
    "ranking here is within one report date of one LP. This is why the allocation was removed "
    "from the score on 2026-12-16."),
    "The order between two LPs (the merged \"All\" view): no sale is observed across LPs.",
    "WSIB positions: WSIB reports do not mark sold funds.",
    ("The size of the score: only the order within a date is tested, not whether 0.7 means a "
    "likelier sale than 0.5 in another report."),
]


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
    sold: dict[str, str], managers: dict[str, str] | None = None,
) -> dict:
    """Ranks at report `prev` of the funds sold at `decision`.

    scores: score_funds output at prev (best first). positions: all rows of that report.
    sold: {fund_key: fund_name} of the funds first reported sold at `decision`.
    managers: {fund_key: manager}, for the test with one weight per manager.
    """
    n = len(scores)
    by_score = {s.fund_key: i for i, s in enumerate(scores, 1)}
    by_age = {s.fund_key: i for i, s in enumerate(oldest_first(scores), 1)}
    ranks = {name: {s.fund_key: i for i, s in enumerate(sorted(scores, key=key), 1)}
             for name, key in VARIANTS.items()}
    positives = [
        {
            "fund_key": s.fund_key,
            "fund_name": s.fund_name,
            "manager": (managers or {}).get(s.fund_key, s.fund_key),
            "score": s.score,
            "score_rank": by_score[s.fund_key],
            "score_pct": percentile(by_score[s.fund_key], n),
            "oldest_rank": by_age[s.fund_key],
            "oldest_pct": percentile(by_age[s.fund_key], n),
            "pct": {name: percentile(r[s.fund_key], n) for name, r in ranks.items()},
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
    decisions: list[dict], n_shuffles: int = N_SHUFFLES, seed: int = SEED,
    by_manager: bool = False,
) -> float | None:
    """Share of random within-date rankings whose mean percentile is at least as good (as low)
    as the score's. None if there is no positive.

    by_manager: each manager weighs the same, whatever the number of its funds sold (the
    mean of the managers' mean percentiles), so that one manager selling several funds
    counts once.
    """
    positives = [p for d in decisions for p in d["positives"]]
    if not positives:
        return None
    count = {}
    for p in positives:
        key = p.get("manager", id(p)) if by_manager else id(p)
        count[key] = count.get(key, 0) + 1

    def weight(p: dict) -> float:
        return 1 / count[p.get("manager", id(p)) if by_manager else id(p)]

    total = sum(weight(p) for p in positives)
    target = sum(weight(p) * p["score_pct"] for p in positives) / total
    rng = random.Random(seed)
    groups = [(d["n_candidates"], [weight(p) for p in d["positives"]])
              for d in decisions if d["positives"]]
    hits = 0
    for _ in range(n_shuffles):
        value = sum(w * percentile(rank, n)
                    for n, weights in groups
                    for w, rank in zip(weights, rng.sample(range(1, n + 1), len(weights)),
                                       strict=True))
        hits += value / total <= target + 1e-12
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
        positions, profiles, _ = read_scoring_inputs(conn, prev)
        scores = score_funds(prev, positions, profiles)
        managers = {k: p.manager for k, p in profiles.items()}
        decisions.append(
            evaluate_decision(prev, decision, scores, positions, sold_by_date[decision], managers)
        )
    return decisions


def _pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def _p(value: float, n_shuffles: int) -> str:
    """p-value as measured: below 1 / n_shuffles when no shuffle did as well."""
    return f"< {1 / n_shuffles:.4f}" if value == 0 else f"{value:.4f}"


def render_markdown(decisions: list[dict], p_value: float | None, n_shuffles: int,
                    p_manager: float | None = None) -> str:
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
            f"{_p(p_value, n_shuffles)}."
        )
        if p_manager is not None:
            n_managers = len({p["manager"] for p in positives})
            lines += ["", (f"Same test with one weight per manager ({n_managers} managers: a "
                           f"manager selling several funds counts once): p-value "
                           f"{_p(p_manager, n_shuffles)}.")]
        lines += ["", "## Signal ablation", "",
                  ("The same candidates ranked by each signal alone and by simpler rules. "
                  "Percentile of the sold funds, lower is better."), "",
                  "| Ranking | Mean | Median |", "|---|---|---|"]
        for name in VARIANTS:
            pcts = [p["pct"][name] for p in positives]
            lines.append(f"| {name} | {_pct(statistics.fmean(pcts))} | "
                         f"{_pct(statistics.median(pcts))} |")
        lines += ["", "## What this evaluation cannot show", ""]
        lines += [f"- {x}" for x in CANNOT_TEST]
        n_dates = sum(bool(d["positives"]) for d in decisions)
        n_managers = len({p["manager"] for p in positives})
        lines.append(
            f"- Precision beyond the sample: {len(positives)} sold funds at {n_dates} of the "
            f"{len(decisions)} sale dates, from {n_managers} managers. The p-values say the score "
            "beats chance; they do not measure how much better it is.")
        lines += ["", "## Score constants", "", SCORE_CONSTANTS]
    else:
        lines.append(f"{len(decisions)} decisions, no sold candidate: nothing to evaluate.")
    return "\n".join(lines) + "\n"


def main() -> None:
    conn = connect_readonly(DB_PATH)
    decisions = evaluate(conn)
    conn.close()
    report = render_markdown(decisions, permutation_p_value(decisions), N_SHUFFLES,
                             permutation_p_value(decisions, by_manager=True))
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()

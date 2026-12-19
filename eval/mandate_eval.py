"""Evaluate mandate parsing against hand-written expected Mandates.

Run from the project root:
    python -m eval.mandate_eval [--model MODEL] [--prompt PATH] [--input PATH]
Each mandate costs one API call.
"""

import argparse
import json
import math
import time
from pathlib import Path

from anthropic import Anthropic

from src.agent import (
    COST_NOTE,
    MANDATE_PROMPT_PATH,
    PRICES_PER_MTOK,
    cost_usd,
    parse_mandate,
)
from src.extract import DEFAULT_MODEL, make_client
from src.fund_filter import core_words
from src.manager_filter import match_manager
from src.schemas import Mandate

INPUT_PATH = Path("data/eval/mandates.jsonl")
NOISE_NOTE = "One run per case: a difference of one case between two reports is within noise."
RESULTS_DIR = Path("eval/results")
SET_FIELDS = {"strategies", "vehicle_types", "regions",
              "exclude_strategies", "exclude_vehicle_types", "exclude_regions"}
MANAGER_FIELDS = {"include_managers", "exclude_managers"}
UNSUPPORTED = "unsupported_criteria"
FIELDS = [f for f in Mandate.model_fields if f != UNSUPPORTED] + [UNSUPPORTED]


def load_cases(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _empty(value: object) -> bool:
    return value is None or value == []


def _same_managers(expected: list[str], got: list[str]) -> bool:
    """Same managers, whatever the writing ("Rhone" or "Rhône Capital")."""
    return len(expected) == len(got) and all(
        match_manager(e, set(got), {}) or match_manager(g, {e}, {})
        for e, g in zip(sorted(expected), sorted(got), strict=True))


def compare(expected: dict, keywords: list[str], got: Mandate) -> dict:
    """{"diffs": {field: (expected, got)}, "added": [fields filled although not expected]}."""
    diffs: dict[str, tuple] = {}
    added: list[str] = []
    for field in FIELDS:
        if field == UNSUPPORTED:
            continue
        value = getattr(got, field)
        # A field missing from the case must stay empty: cases can be older than the field.
        exp = expected.get(field, [] if isinstance(value, list) else None)
        if field in MANAGER_FIELDS:
            same = _same_managers(exp, value)
        elif field == "include_funds":  # "KKR Asian funds" or "KKR Asian"
            same = sorted(map(core_words, exp)) == sorted(map(core_words, value))
        else:
            same = set(exp) == set(value) if field in SET_FIELDS else exp == value
        if not same:
            diffs[field] = (exp, value)
        if _empty(exp) and not _empty(value):
            added.append(field)

    entries = [c.lower() for c in got.unsupported_criteria]
    if keywords:
        ok = all(any(k.lower() in e for e in entries) for k in keywords)
    else:
        ok = not entries
        if entries:
            added.append(UNSUPPORTED)
    if not ok:
        diffs[UNSUPPORTED] = (keywords, got.unsupported_criteria)
    return {"diffs": diffs, "added": added}


def evaluate_case(case: dict, client: Anthropic, model: str,
                  prompt_path: Path = MANDATE_PROMPT_PATH,
                  prices: dict[str, tuple[float, float]] = PRICES_PER_MTOK) -> dict:
    """Parse one mandate and compare it; a failure is recorded, never raised."""
    result = {"id": case["id"], "text": case["text"], "error": None, "diffs": {},
              "added": [], "latency_s": None, "input_tokens": 0, "output_tokens": 0,
              "cost_usd": None}
    start = time.perf_counter()
    try:
        mandate, usage = parse_mandate(case["text"], client, model, prompt_path)
    except Exception as e:  # noqa: BLE001 - a failed parse is a failed mandate, the run goes on
        result["error"] = f"{type(e).__name__}: {e}"
        result["ok"] = False
        return result
    result["latency_s"] = time.perf_counter() - start
    result["input_tokens"], result["output_tokens"] = usage.input_tokens, usage.output_tokens
    result["cost_usd"] = cost_usd(model, usage.input_tokens, usage.output_tokens, prices)
    result.update(compare(case["expected"], case["unsupported_keywords"], mandate))
    result["ok"] = not result["diffs"]
    return result


def nearest_rank(values: list[float], q: float) -> float | None:
    """q-quantile (0 < q <= 1) by the nearest-rank method."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(math.ceil(q * len(ordered)) - 1, 0)]


def _fmt(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, list):
        return "[" + ", ".join(sorted(map(str, value))) + "]"
    return str(value)


def render_markdown(results: list[dict], model: str, prompt_version: str) -> str:
    n = len(results)
    lines = [f"# Mandate parsing evaluation: {model}, prompt {prompt_version}", "",
             NOISE_NOTE, COST_NOTE, "",
             "| # | Mandate | Result |", "|---|---|---|"]
    for r in results:
        if r["error"]:
            outcome = f"ERROR: {r['error']}"
        elif r["ok"]:
            outcome = "pass"
        else:
            outcome = "; ".join(
                f"{f}: expected {_fmt(e)}, got {_fmt(g)}" for f, (e, g) in r["diffs"].items()
            )
        lines.append(f"| {r['id']} | {r['text']} | {outcome} |".replace("\n", " "))

    lines += ["", "## Per-field accuracy", "",
              "A mandate that failed to parse counts as wrong on every field.", "",
              "| Field | Correct |", "|---|---|"]
    for field in FIELDS:
        correct = sum(1 for r in results if not r["error"] and field not in r["diffs"])
        lines.append(f"| {field} | {correct}/{n} |")

    added = [(r["id"], f) for r in results for f in r["added"]]
    lines += ["", "## Added criteria (filled although the mandate did not ask)", ""]
    lines += [f"- #{i}: {f}" for i, f in added] or ["none"]

    latencies = [r["latency_s"] for r in results if r["latency_s"] is not None]
    costs = [r["cost_usd"] for r in results if r["cost_usd"] is not None]
    priced = costs and len(costs) == len(latencies)
    p50, p95 = nearest_rank(latencies, 0.5), nearest_rank(latencies, 0.95)
    lines += [
        "",
        "## Summary",
        "",
        f"- Mandates fully correct: {sum(r['ok'] for r in results)}/{n}",
        f"- Parse errors: {sum(1 for r in results if r['error'])}",
        f"- Added criteria: {len(added)}",
        (f"- Tokens: {sum(r['input_tokens'] for r in results)} in / "
        f"{sum(r['output_tokens'] for r in results)} out"),
        f"- Total cost: {f'${sum(costs):.4f}' if priced else 'n/a (no price for this model)'}",
        "- Latency p50 / p95: "
        + (f"{p50:.2f} s / {p95:.2f} s" if latencies else "n/a"),
        "",
    ]
    return "\n".join(lines)


def report_path(model: str, prompt_path: Path, input_path: Path) -> Path:
    return RESULTS_DIR / f"mandate_eval_{model}_{prompt_path.stem}_{input_path.stem}.md"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--prompt", type=Path, default=MANDATE_PROMPT_PATH,
                        help=f"Mandate prompt file (default: {MANDATE_PROMPT_PATH}).")
    parser.add_argument("--input", type=Path, default=INPUT_PATH)
    args = parser.parse_args()

    client = make_client()
    results = []
    for case in load_cases(args.input):
        results.append(evaluate_case(case, client, args.model, args.prompt))
        print(f"#{case['id']}: {'pass' if results[-1]['ok'] else 'FAIL'}")
    report = render_markdown(results, args.model, args.prompt.stem)
    out = report_path(args.model, args.prompt, args.input)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    print(f"\n{report}")


if __name__ == "__main__":
    main()

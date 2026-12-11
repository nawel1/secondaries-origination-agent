"""Compare hand labels with the raw model classification (classify cache, not the
corrected profiles).

Run from the project root: python -m eval.classification_eval [--labels PATH]
"""

import argparse
import csv
import json
from pathlib import Path
from typing import get_args

from src.classify import CACHE_PATH
from src.schemas import Region, Strategy, VehicleType

LABELS_PATH = Path("data/eval/classification_labels.csv")
CORRECTIONS_PATH = Path("data/eval/fund_profiles_corrections.csv")
OUT_PATH = Path("eval/results/classification_eval.md")
VOCAB = {
    "strategy": set(get_args(Strategy)),
    "vehicle_type": set(get_args(VehicleType)),
    "region": set(get_args(Region)),
}
FIELDS = list(VOCAB)
CONFIDENCES = ["high", "medium", "low"]
UNKNOWN = "?"  # label for one field the labeller could not decide


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def load_cache(path: Path) -> dict[str, dict]:
    """Raw model profiles by fund_key."""
    profiles = json.loads(path.read_text(encoding="utf-8"))["profiles"]
    return {p["fund_key"]: p for p in profiles}


def is_unsure(row: dict) -> bool:
    return row["unsure"].lower() == "yes"


def validate_labels(rows: list[dict]) -> None:
    """Raise ValueError listing every row with an invalid or missing label."""
    errors = []
    for line, row in enumerate(rows, 2):  # line 1 is the header
        problems = []
        if row["unsure"].lower() not in ("", "yes", "no"):
            problems.append(f"unsure={row['unsure']!r} (expected yes, no or empty)")
        for field, allowed in VOCAB.items():
            value = row[field]
            if not value:
                if not is_unsure(row):
                    problems.append(f"{field} is empty")
            elif value != UNKNOWN and value not in allowed:
                problems.append(f"{field}={value!r} not in {sorted(allowed)} or '{UNKNOWN}'")
        if problems:
            errors.append(f"line {line} ({row['fund_key']}): " + "; ".join(problems))
    if errors:
        raise ValueError("invalid labels:\n" + "\n".join(errors))


def blind_violations(rows: list[dict], corrections: list[dict]) -> list[str]:
    """Labelled funds that appear in the corrections file (no longer blind)."""
    corrected = {c["fund_key"] for c in corrections}
    return [r["fund_key"] for r in rows if r["fund_key"] in corrected]


def evaluate(rows: list[dict], profiles: dict[str, dict]) -> dict:
    """Accuracy of the model against the labels.

    Unsure rows are left out; a field labelled "?" is left out for that fund only and
    counted in field_unknown.
    """
    missing = [r["fund_key"] for r in rows if r["fund_key"] not in profiles]
    if missing:
        raise ValueError(f"no model profile for: {missing}")
    labelled = [r for r in rows if not is_unsure(r)]
    unsure = [r for r in rows if is_unsure(r)]

    correct = {f: 0 for f in FIELDS}
    known = {f: 0 for f in FIELDS}
    unknown = {f: 0 for f in FIELDS}
    by_conf = {c: {"funds": 0, "funds_correct": 0, "fields_correct": 0, "fields_known": 0}
               for c in CONFIDENCES}
    disagreements = []
    for row in labelled:
        model = profiles[row["fund_key"]]
        fields = [f for f in FIELDS if row[f] != UNKNOWN]
        wrong = [f for f in fields if model[f] != row[f]]
        for f in FIELDS:
            if f in fields:
                known[f] += 1
                correct[f] += f not in wrong
            else:
                unknown[f] += 1
        for f in wrong:
            disagreements.append({"fund_key": row["fund_key"], "fund_name": row["fund_name"],
                                  "field": f, "label": row[f], "model": model[f],
                                  "confidence": model["confidence"], "note": row["note"]})
        stats = by_conf[model["confidence"]]
        stats["funds"] += 1
        stats["funds_correct"] += not wrong
        stats["fields_correct"] += len(fields) - len(wrong)
        stats["fields_known"] += len(fields)

    return {
        "n_labelled": len(labelled),
        "field_correct": correct,
        "field_known": known,
        "field_unknown": unknown,
        "by_confidence": by_conf,
        "disagreements": disagreements,
        "unsure": [
            {"fund_key": r["fund_key"], "fund_name": r["fund_name"], "note": r["note"],
             "model": {f: profiles[r["fund_key"]][f] for f in FIELDS}}
            for r in unsure
        ],
    }


def _ratio(k: int, n: int) -> str:
    return f"{k}/{n} ({100 * k / n:.0f}%)" if n else "n/a"


def render_markdown(result: dict, violations: list[str], cache_path: Path) -> str:
    n = result["n_labelled"]
    lines = [
        "# Fund classification evaluation",
        "",
        f"Hand labels vs raw model output ({cache_path.name}), before any manual correction.",
        "",
        "## Blind check",
        "",
    ]
    if violations:
        lines.append("These labelled funds are in the corrections file, so their labels may "
                     "not be blind:")
        lines += [f"- {k}" for k in violations]
    else:
        lines.append("OK: no labelled fund is in the corrections file.")

    lines += ["", f"## Accuracy per field ({n} labelled funds, unsure rows excluded)", "",
              f"A field labelled '{UNKNOWN}' is excluded for that fund and counted as unknown.",
              "", "| Field | Correct | Unknown ('?') |", "|---|---|---|"]
    lines += [f"| {f} | {_ratio(result['field_correct'][f], result['field_known'][f])} | "
              f"{result['field_unknown'][f]} |" for f in FIELDS]

    lines += ["", "## Accuracy by model confidence", "",
              "Fully correct: every field with a known label matches.", "",
              "| Confidence | Funds | Fields correct | Funds fully correct |", "|---|---|---|---|"]
    for conf, s in result["by_confidence"].items():
        lines.append(f"| {conf} | {s['funds']} | {_ratio(s['fields_correct'], s['fields_known'])} "
                     f"| {_ratio(s['funds_correct'], s['funds'])} |")

    lines += ["", "## Disagreements", ""]
    if result["disagreements"]:
        lines += ["| Fund | Field | Label | Model | Confidence | Note |",
                  "|---|---|---|---|---|---|"]
        lines += [f"| {d['fund_name']} | {d['field']} | {d['label']} | {d['model']} | "
                  f"{d['confidence']} | {d['note']} |" for d in result["disagreements"]]
    else:
        lines.append("none")

    lines += ["", f"## Unsure labels ({len(result['unsure'])}, not counted)", ""]
    lines += [f"- {u['fund_name']}: model says "
              + ", ".join(f"{f}={v}" for f, v in u["model"].items())
              + (f" (note: {u['note']})" if u["note"] else "")
              for u in result["unsure"]] or ["none"]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels", type=Path, default=LABELS_PATH)
    args = parser.parse_args()

    rows = read_csv(args.labels)
    validate_labels(rows)
    result = evaluate(rows, load_cache(CACHE_PATH))
    report = render_markdown(result, blind_violations(rows, read_csv(CORRECTIONS_PATH)),
                             CACHE_PATH)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()

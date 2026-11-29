"""Compare funds extracted as sold with the hand-made ground truth."""

import csv
import json
from pathlib import Path

positions = json.loads(Path("data/interim/operf_pe_2026Q2_positions.json").read_text(encoding="utf-8"))
with Path("data/eval/sold_funds.csv").open(encoding="utf-8", newline="") as f:
    expected = {row["fund_name"].strip() for row in csv.DictReader(f)}

extracted = {p["fund_name"] for p in positions if p["sold_secondary"]}
print(f"{len(extracted)} extracted vs {len(expected)} expected")
print("Missing:", sorted(expected - extracted) or "none")
print("Unexpected:", sorted(extracted - expected) or "none")
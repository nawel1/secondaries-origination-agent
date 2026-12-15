import csv
import json
import sqlite3
from datetime import date

import pytest

from eval.classification_eval import (
    WSIB_FIELDS,
    blind_violations,
    evaluate,
    load_cache,
    read_csv,
    render_markdown,
    validate_labels,
)
from eval.make_classification_sheet import (
    COLUMNS,
    WSIB_COLUMNS,
    WSIB_N,
    latest_navs,
    pick_wsib,
    sheet_rows,
    write_sheet,
)
from src.db import create_schema, insert_other_lp_fund, insert_position
from tests.helpers import make_position

FUNDS = [
    {"fund_key": "kkr asian fund ii", "fund_name": "KKR Asian Fund II", "vintage": "2013"},
    {"fund_key": "usv 2016", "fund_name": "USV 2016", "vintage": "2016"},
    {"fund_key": "mystery fund", "fund_name": "Mystery Fund", "vintage": "2010"},
]
PROFILES = [
    {"fund_key": "kkr asian fund ii", "manager": "KKR", "series": "KKR Asian Fund",
     "series_number": 2, "strategy": "buyout", "vehicle_type": "direct", "region": "asia",
     "is_evergreen": False, "confidence": "high"},
    {"fund_key": "usv 2016", "manager": "Union Square Ventures", "series": "USV",
     "series_number": None, "strategy": "growth", "vehicle_type": "direct",
     "region": "north_america", "is_evergreen": False, "confidence": "medium"},
    {"fund_key": "mystery fund", "manager": "Unknown", "series": "Mystery Fund",
     "series_number": None, "strategy": "other", "vehicle_type": "direct", "region": "global",
     "is_evergreen": False, "confidence": "low"},
]


def _label(fund_key, strategy="", vehicle_type="", region="", unsure="", note="") -> dict:
    name = next(f["fund_name"] for f in FUNDS if f["fund_key"] == fund_key)
    return {"fund_key": fund_key, "fund_name": name, "vintage": "", "latest_nav_musd": "",
            "strategy": strategy, "vehicle_type": vehicle_type, "region": region,
            "unsure": unsure, "note": note}


LABELS = [
    _label("kkr asian fund ii", "buyout", "direct", "asia"),
    _label("usv 2016", "venture", "direct", "north_america", note="early-stage VC"),
    _label("mystery fund", unsure="yes", note="cannot tell from the name"),
]


@pytest.fixture
def cache_path(tmp_path):
    path = tmp_path / "fund_profiles__classify_v2__test.json"
    path.write_text(json.dumps({"profiles": PROFILES}), encoding="utf-8")
    return path


# Labelling sheet


def test_sheet_has_empty_labels_and_no_model_answer(tmp_path):
    rows = sheet_rows(FUNDS, {"kkr asian fund ii": 120.5})
    assert list(rows[0]) == COLUMNS
    assert rows[0]["latest_nav_musd"] == 120.5
    assert rows[1]["latest_nav_musd"] == ""
    for row in rows:
        assert all(row[c] == "" for c in ["strategy", "vehicle_type", "region", "unsure", "note"])

    path = tmp_path / "labels.csv"
    write_sheet(path, rows)
    text = path.read_text(encoding="utf-8")
    assert "buyout" not in text and "confidence" not in text
    assert [r["fund_key"] for r in csv.DictReader(text.splitlines())] == [
        f["fund_key"] for f in FUNDS
    ]


def test_sheet_refuses_to_overwrite_labels(tmp_path):
    path = tmp_path / "labels.csv"
    path.write_text("my labels", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_sheet(path, sheet_rows(FUNDS, {}))
    assert path.read_text(encoding="utf-8") == "my labels"


def test_latest_navs_uses_latest_report(tmp_path):
    conn = sqlite3.connect(tmp_path / "portfolio.db")
    create_schema(conn)
    insert_position(conn, make_position(fund_name="USV 2016", vintage=2016,
                                        as_of=date(2026, 3, 31), nav_musd=40.0), [])
    insert_position(conn, make_position(fund_name="USV 2016", vintage=2016, nav_musd=45.0), [])
    assert latest_navs(conn, ["usv 2016", "absent fund"]) == {"usv 2016": 45.0,
                                                              "absent fund": None}


# Evaluation


def test_validate_labels_lists_invalid_and_empty_rows():
    rows = [
        _label("kkr asian fund ii", "real_estate", "direct", "asia"),
        _label("usv 2016", "venture", "", "north_america"),
        _label("mystery fund", unsure="yes"),  # unsure rows may stay empty
    ]
    with pytest.raises(ValueError) as error:
        validate_labels(rows)
    message = str(error.value)
    assert "line 2 (kkr asian fund ii): strategy='real_estate' not in" in message
    assert "line 3 (usv 2016): vehicle_type is empty" in message
    assert "mystery fund" not in message
    validate_labels(LABELS)  # valid


def test_evaluate_accuracy_unsure_and_disagreements(cache_path):
    result = evaluate(LABELS, load_cache(cache_path))

    assert result["n_labelled"] == 2
    assert result["field_correct"] == {"strategy": 1, "vehicle_type": 2, "region": 2}
    assert result["by_confidence"]["high"] == {"funds": 1, "funds_correct": 1,
                                               "fields_correct": 3, "fields_known": 3}
    assert result["by_confidence"]["medium"] == {"funds": 1, "funds_correct": 0,
                                                 "fields_correct": 2, "fields_known": 3}
    assert result["by_confidence"]["low"]["funds"] == 0  # the low one is unsure
    [d] = result["disagreements"]
    assert (d["fund_key"], d["field"], d["label"], d["model"]) == (
        "usv 2016", "strategy", "venture", "growth")
    assert [u["fund_key"] for u in result["unsure"]] == ["mystery fund"]


def test_blind_check_reports_corrected_funds():
    corrections = [{"fund_key": "usv 2016", "field": "series", "value": "USV"}]
    assert blind_violations(LABELS, corrections) == ["usv 2016"]
    assert blind_violations(LABELS, []) == []


def test_report_and_files_round_trip(tmp_path, cache_path):
    labels_path = tmp_path / "labels.csv"
    with labels_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(LABELS)
    rows = read_csv(labels_path)
    validate_labels(rows)
    md = render_markdown(evaluate(rows, load_cache(cache_path)), ["usv 2016"], cache_path)

    assert "| strategy | 1/2 (50%) |" in md
    assert "| USV 2016 | strategy | venture | growth | medium | early-stage VC |" in md
    assert "- usv 2016" in md  # blind check warning
    assert "- Mystery Fund: model says strategy=other" in md
    assert "| low | 0 | n/a | n/a |" in md


def test_missing_model_profile_raises(cache_path):
    with pytest.raises(ValueError, match="no model profile"):
        evaluate([_label("kkr asian fund ii", "buyout", "direct", "asia") | {"fund_key": "x"}],
                 load_cache(cache_path))


def test_question_mark_excludes_one_field_only(cache_path):
    rows = [
        # region unknown; strategy and vehicle_type still count (both match the model)
        _label("kkr asian fund ii", "buyout", "direct", "?"),
        # strategy unknown: the model's "growth" is neither right nor wrong
        _label("usv 2016", "?", "direct", "europe"),
    ]
    validate_labels(rows)
    result = evaluate(rows, load_cache(cache_path))

    assert result["field_known"] == {"strategy": 1, "vehicle_type": 2, "region": 1}
    assert result["field_correct"] == {"strategy": 1, "vehicle_type": 2, "region": 0}
    assert result["field_unknown"] == {"strategy": 1, "vehicle_type": 0, "region": 1}
    assert [(d["fund_key"], d["field"]) for d in result["disagreements"]] == [
        ("usv 2016", "region")
    ]
    high = result["by_confidence"]["high"]
    assert (high["fields_correct"], high["fields_known"], high["funds_correct"]) == (2, 2, 1)

    md = render_markdown(result, [], cache_path)
    assert "| strategy | 1/1 (100%) | 1 |" in md
    assert "| region | 0/1 (0%) | 1 |" in md


def test_question_mark_is_valid_but_other_symbols_are_not():
    validate_labels([_label("usv 2016", "?", "?", "?")])
    with pytest.raises(ValueError, match="strategy='??'"):
        validate_labels([_label("usv 2016", "??", "direct", "asia")])


# Funds only WSIB holds


def _wsib_db(names_navs_operf: list[tuple[str, float, int]]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    create_schema(conn)
    for name, nav, held_by_operf in names_navs_operf:
        insert_other_lp_fund(conn, {
            "lp": "WSIB", "as_of": "2026-06-30", "fund_key": f"wsib: {name.lower()}",
            "fund_name": name, "section": "Growth Equity", "vintage": 2015,
            "vintage_source": "first_investment", "held_by_operf": held_by_operf, "parallel": 0,
            "commitment_musd": 1.0, "contributed_musd": 1.0, "distributed_musd": 0.0,
            "nav_musd": nav, "n_rows": 1, "source_file": "wsib.pdf", "source_pages": "[2]"})
    return conn


def test_wsib_sheet_is_blank_seeded_and_only_draws_eligible_funds():
    eligible = [(f"Fund {i:02}", 1.0 + i, 0) for i in range(WSIB_N + 5)]
    rows = pick_wsib(_wsib_db([
        *eligible, ("Held By Operf", 50.0, 1), ("Too Small", 0.9, 0),
        ("Advent International GPE VIII-B, L.P.", 50.0, 0),  # answered in the prompt
        ("Evergreen Park Investment Fund, L.P.", 50.0, 0),
    ]))
    assert len(rows) == WSIB_N
    assert {r["fund_name"] for r in rows} < {name for name, _, _ in eligible}
    assert rows == pick_wsib(_wsib_db(eligible))  # same seed, same funds
    for row in rows:
        assert list(row) == WSIB_COLUMNS  # no section: Claude gets it, the labeller does not
        assert all(row[c] == "" for c in [*WSIB_FIELDS, "unsure", "note"])


def test_wsib_mode_also_checks_evergreen(cache_path):
    rows = [
        {**_label("kkr asian fund ii", "buyout", "direct", "asia"), "is_evergreen": "no"},
        {**_label("usv 2016", "growth", "direct", "north_america"), "is_evergreen": "yes"},
        {**_label("mystery fund", "other", "direct", "global"), "is_evergreen": "?"},
    ]
    validate_labels(rows, WSIB_FIELDS)
    result = evaluate(rows, load_cache(cache_path), WSIB_FIELDS)
    evergreen = (result["field_correct"]["is_evergreen"], result["field_known"]["is_evergreen"])
    assert evergreen == (1, 2)
    [d] = result["disagreements"]
    assert (d["fund_key"], d["field"], d["label"], d["model"]) == (
        "usv 2016", "is_evergreen", "yes", "no")
    assert "| is_evergreen | 1/2 (50%) | 1 |" in render_markdown(result, [], cache_path)

    with pytest.raises(ValueError, match="is_evergreen='false'"):
        validate_labels([{**rows[0], "is_evergreen": "false"}], WSIB_FIELDS)

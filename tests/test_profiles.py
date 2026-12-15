import csv

import pytest
from pydantic import ValidationError

from src.profiles import apply_corrections, corrected_fields
from src.schemas import FundProfile


def _profile(**overrides) -> FundProfile:
    data = {
        "fund_key": "noal",
        "manager": "Unknown",
        "series": "NOAL",
        "series_number": None,
        "strategy": "other",
        "vehicle_type": "direct",
        "region": "europe",
        "is_evergreen": False,
        "confidence": "low",
    }
    return FundProfile(**{**data, **overrides})


def _fix(field: str, value: str, fund_key: str = "noal") -> dict:
    return {"fund_key": fund_key, "field": field, "value": value}


def test_correction_overrides_value():
    [p] = apply_corrections([_profile()], [_fix("manager", "BRG (formerly Novalpina Capital)")])
    assert p.manager == "BRG (formerly Novalpina Capital)"
    assert p.strategy == "other"


def test_correction_converts_bool_and_int():
    [p] = apply_corrections(
        [_profile()], [_fix("is_evergreen", " TRUE "), _fix("series_number", "1")]
    )
    assert p.is_evergreen is True
    assert p.series_number == 1

    [p] = apply_corrections(
        [_profile(is_evergreen=True, series_number=3)],
        [_fix("is_evergreen", "false"), _fix("series_number", "")],
    )
    assert p.is_evergreen is False
    assert p.series_number is None


def test_correction_unknown_fund_key_raises():
    with pytest.raises(ValueError, match="missing fund"):
        apply_corrections([_profile()], [_fix("manager", "X", fund_key="missing fund")])


def test_correction_unknown_field_raises():
    with pytest.raises(ValueError, match="sector"):
        apply_corrections([_profile()], [_fix("sector", "tech")])


def test_correction_invalid_strategy_raises():
    with pytest.raises(ValidationError):
        apply_corrections([_profile()], [_fix("strategy", "real_estate")])


def test_correction_does_not_modify_input():
    original = _profile()
    before = original.model_dump()
    apply_corrections([original], [_fix("manager", "BRG"), _fix("is_evergreen", "true")])
    assert original.model_dump() == before


def test_duplicate_correction_raises():
    with pytest.raises(ValueError, match="duplicate"):
        apply_corrections([_profile()], [_fix("manager", "A"), _fix("manager", "B")])


def test_corrected_fields_lists_only_changed_values():
    original = _profile()
    [corrected] = apply_corrections(
        [original], [_fix("manager", "BRG"), _fix("strategy", "other")]
    )
    assert corrected_fields(original, corrected) == ["manager"]
    assert corrected_fields(original, original) == []


def test_psg_funds_are_corrected_to_their_own_manager():
    """WSIB's PSG funds were classified under Providence Equity Partners."""
    with open("data/eval/fund_profiles_corrections.csv", encoding="utf-8", newline="") as f:
        psg = {r["fund_key"] for r in csv.DictReader(f)
               if r["field"] == "manager" and r["value"] == "PSG"}
    assert psg == {"wsib: providence strategic growth europe", "wsib: psg europe ii",
                   "wsib: psg europe iii", "wsib: psg v", "wsib: psg vi"}

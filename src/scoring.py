"""Rule-based sale score: signals first, then a separate weighted combination."""

from datetime import date

from src.schemas import FundProfile, FundScore

MIN_NAV_MUSD = 1.0
AGE_START = 5
AGE_FULL = 12
WEIGHTS = {"age": 0.5, "non_reup": 0.5}


def _clip(x: float) -> float:
    return min(max(x, 0.0), 1.0)


def is_candidate(position: dict) -> bool:
    """A position of the report can be offered: NAV >= MIN_NAV_MUSD and not sold."""
    return position["nav_musd"] >= MIN_NAV_MUSD and not position["sold_secondary"]


# Signals


def age_signal(age: int) -> float:
    """0 up to AGE_START years, 1 from AGE_FULL years, linear in between."""
    return _clip((age - AGE_START) / (AGE_FULL - AGE_START))


def has_later_fund(position: dict, positions: list[dict], profiles: dict[str, FundProfile]) -> bool:
    """True if a successor is in positions: another fund of the same series and the same
    vehicle_type (a co-investment is not a successor of the main fund), later vintage. A fund
    without a vintage is later than any other: nothing is invested in it yet."""
    profile = profiles[position["fund_key"]]
    return any(
        p["fund_key"] != position["fund_key"]
        and profiles[p["fund_key"]].series == profile.series
        and profiles[p["fund_key"]].vehicle_type == profile.vehicle_type
        and (p["vintage"] is None or p["vintage"] > position["vintage"])
        for p in positions
    )


def non_reup_signal(age: int, is_evergreen: bool, later_fund: bool) -> float:
    """1 if a closed-end fund old enough to have a successor has none in the portfolio."""
    return float(not is_evergreen and age >= AGE_START and not later_fund)


def latest_allocation(allocation: list[dict], as_of: date) -> dict:
    """Latest allocation row with as_of <= the scoring date."""
    rows = [r for r in allocation if r["as_of"] <= as_of]
    if not rows:
        raise ValueError(f"no allocation row on or before {as_of}")
    return max(rows, key=lambda r: r["as_of"])


def allocation_pressure(row: dict) -> float:
    """0 at or below target, 1 at or above the top of the range."""
    span = row["range_high_pct"] - row["target_pct"]
    return _clip((row["actual_pct"] - row["target_pct"]) / span)


# Combination


def fund_score(signals: dict[str, float]) -> float:
    """Weighted sum of the fund signals."""
    return sum(WEIGHTS[name] * value for name, value in signals.items())


def score_funds(
    as_of: date,
    positions: list[dict],
    profiles: dict[str, FundProfile],
    allocation: list[dict],
) -> list[FundScore]:
    """Score the candidate funds of the report at as_of, best first.

    positions: rows of one LP's report with fund_key, fund_name, vintage, nav_musd, sold_secondary.
    """
    alloc = latest_allocation(allocation, as_of)
    pressure = allocation_pressure(alloc)
    alloc_reason = f"PE allocation {alloc['actual_pct']:.1f}% vs {alloc['target_pct']:.1f}% target"

    scores = []
    for p in positions:
        if not is_candidate(p) or p["vintage"] is None:
            continue
        profile = profiles[p["fund_key"]]
        age = as_of.year - p["vintage"]
        later = has_later_fund(p, positions, profiles)
        signals = {
            "age": age_signal(age),
            "non_reup": non_reup_signal(age, profile.is_evergreen, later),
        }
        reasons = [f"{age} years old"]
        if profile.is_evergreen:
            reasons.append("evergreen fund")
        elif signals["non_reup"]:
            reasons.append("no successor fund of the series in the portfolio")
        reasons.append(alloc_reason)
        scores.append(
            FundScore(
                fund_key=p["fund_key"],
                fund_name=p["fund_name"],
                vintage=p["vintage"],
                nav_musd=p["nav_musd"],
                age_signal=signals["age"],
                non_reup_signal=signals["non_reup"],
                allocation_pressure=pressure,
                score=fund_score(signals) * (0.5 + 0.5 * pressure),
                reasons=reasons,
            )
        )
    return sorted(scores, key=lambda s: (-s.score, -s.nav_musd, s.fund_key))

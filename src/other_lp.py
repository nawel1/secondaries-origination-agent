"""Funds of another LP (WSIB) as they are ranked: one per LP and fund, from its report rows."""

import json

from src.managers import fund_key
from src.matching import LEGAL_RE, SECOND_COMMITMENT_RE, SECONDARY_RE, is_secondary


def other_lp_key(lp: str, fund_name: str) -> str:
    """Key of a fund OPERF does not hold. The LP prefix keeps it apart from the OPERF keys.

    Row labels and legal suffixes are ignored, numerals stay as printed: "X IV, L.P.
    (Secondary Purchase)" and "X IV, L.P." both give "wsib: x iv".
    """
    name = SECOND_COMMITMENT_RE.sub("", SECONDARY_RE.sub("", fund_key(fund_name)))
    return f"{lp.lower()}: {LEGAL_RE.sub('', name).strip(' ,')}"


def _vintage(rows: list[dict], operf_vintage: int | None) -> tuple[int | None, str | None]:
    """(vintage, where it comes from).

    OPERF's vintage when it holds the fund, else the year of the LP's first investment (the
    vintage or a little later). A secondary purchase date says nothing about the vintage.
    """
    if operf_vintage is not None:
        return operf_vintage, "operf"
    dates = [r["initial_investment_date"] for r in rows
             if r["initial_investment_date"] and not is_secondary(r["fund_name"])]
    return (int(min(dates)[:4]), "first_investment") if dates else (None, None)


def group_funds(rows: list[dict], operf_vintages: dict[str, int]) -> list[dict]:
    """other_lp_funds rows from the positions of one report of one LP.

    rows: other_lp_positions columns, with the fund_key and match_type of fund_matches
    (fund_key null: OPERF does not hold the fund). Amounts of the same fund are added up.
    """
    groups: dict[str, list[dict]] = {}
    for r in rows:
        key = r["fund_key"] or other_lp_key(r["lp"], r["fund_name"])
        groups.setdefault(key, []).append(r)

    funds = []
    for key, group in groups.items():
        main = next((r for r in group if not is_secondary(r["fund_name"])
                     and not SECOND_COMMITMENT_RE.search(r["fund_name"].lower())), group[0])
        vintage, vintage_source = _vintage(group, operf_vintages.get(key))
        funds.append({
            "lp": main["lp"],
            "as_of": main["as_of"],
            "fund_key": key,
            "fund_name": main["fund_name"],
            "section": main["section"],
            "vintage": vintage,
            "vintage_source": vintage_source,
            "held_by_operf": int(main["fund_key"] is not None),
            "parallel": int(any(r["match_type"] == "parallel_vehicle" for r in group)),
            **{f: sum(r[f] for r in group) for f in (
                "commitment_musd", "contributed_musd", "distributed_musd", "nav_musd")},
            "n_rows": len(group),
            "source_file": main["source_file"],
            "source_pages": json.dumps(sorted({r["source_page"] for r in group})),
        })
    return funds

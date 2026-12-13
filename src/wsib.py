"""Read the WSIB private equity report (a regular table) into positions, without a model."""

import re
from datetime import datetime

from src.schemas import Position, PrintedTotal, ReportPage

TABLE_TITLE = "Performance Summary By Strategy"
SECTIONS = {
    "Corporate Finance/Buyout - Large", "Corporate Finance/Buyout - Mega",
    "Corporate Finance/Buyout - Mid", "Corporate Finance/Buyout - Small", "Distressed Debt",
    "Growth Equity", "Mezzanine", "Real Estate - Debt", "Co-Investment", "Special Situation",
    "Venture Capital",
}
# Text hidden behind the first section heading.
HIDDEN_TEXT = " Contributions Unfunded - Local Adjusted Market Value Distributions"
BOILERPLATE_RE = re.compile(
    r"Washington State Investment Board$|Performance Summary By Strategy \(Base\)$|As of \w+ \d"
    r"|Investment Name Initial |Hamilton Lane \| 2-\d+$|\([12]\) "
)
# Any fund line, whatever its numbers look like: an independent row count.
WSIB_ROW_RE = re.compile(r"^.+ (?:\d{1,2}/\d{1,2}/\d{4}|N/A) [\d,]{4,} ", re.MULTILINE)

_AMOUNT = r"(?:-|\(?\$?[\d,]+(?:\.\d+)?\)?)"
_FIGURES = (
    rf"(?P<amounts>{_AMOUNT}(?: {_AMOUNT}){{5}}) (?P<multiple>-?[\d.]+x|N/A) "
    rf"(?P<gain>{_AMOUNT}) (?P<irr>> 100%|\(?-?[\d.]+%\)?|N/A)$"
)
FUND_RE = re.compile(rf"(?P<name>.+?) (?P<date>\d{{1,2}}/\d{{1,2}}/\d{{4}}|N/A) {_FIGURES}")
TOTAL_RE = re.compile(rf"(?:Subtotal (?P<section>.+?)|Total Portfolio) {_FIGURES}")


def _number(text: str) -> float | None:
    """'1,234' -> 1234; '(1,234)' -> -1234; '-' -> 0; 'N/A' -> None."""
    if text == "N/A":
        return None
    if text == "-":
        return 0.0
    value = float(re.sub(r"[$,()x%]", "", text))
    return -value if text.startswith("(") else value


def _figures(match: re.Match) -> tuple[dict, str | None]:
    """(amounts in $M by field name, problem in the row's own arithmetic)."""
    commitment, paid_in, unfunded, nav, distributed, total = map(
        _number, match["amounts"].split()
    )
    gain = _number(match["gain"])
    problem = None
    if abs(nav + distributed - total) > 2 or abs(total - paid_in - gain) > 2:  # dollars
        problem = "total value or gain does not add up"
    return {
        "commitment_musd": commitment / 1e6, "contributed_musd": paid_in / 1e6,
        "unfunded_musd": unfunded / 1e6, "nav_musd": nav / 1e6,
        "distributed_musd": distributed / 1e6,
    }, problem


def extract_wsib(pages: list[ReportPage]) -> tuple[list[Position], list[PrintedTotal]]:
    """All funds of the report and its printed totals (section None: whole portfolio).

    Raises ValueError listing every line it does not recognize or that does not add up.
    """
    positions: list[Position] = []
    totals: list[PrintedTotal] = []
    problems: list[str] = []
    section, sections = None, []
    for page in pages:
        if TABLE_TITLE not in page.text:
            continue
        for line in page.text.splitlines():
            problem = None
            if m := TOTAL_RE.fullmatch(line):
                amounts, problem = _figures(m)
                # Printed "Special Situation", then "Subtotal Special Situations".
                if m["section"] and m["section"].removesuffix("s") != section:
                    problem = f"subtotal found in section {section}"
                totals.append(PrintedTotal(section=section if m["section"] else None, **amounts))
            elif m := FUND_RE.fullmatch(line):
                amounts, problem = _figures(m)
                over_100 = m["irr"] == "> 100%"
                positions.append(Position(
                    lp="WSIB",
                    fund_name=m["name"],
                    initial_investment_date=None if m["date"] == "N/A"
                    else datetime.strptime(m["date"], "%m/%d/%Y").date(),
                    section=section,
                    tvpi_reported=_number(m["multiple"]),
                    irr_reported_pct=None if over_100 else _number(m["irr"]),
                    note="IRR printed as > 100%" if over_100 else None,
                    as_of=page.as_of,
                    source_file=page.source_file,
                    source_page=page.page_number,
                    **amounts,
                ))
            elif line.removesuffix(HIDDEN_TEXT) in SECTIONS:
                section = line.removesuffix(HIDDEN_TEXT)
                sections.append(section)
            elif not BOILERPLATE_RE.match(line):
                problem = "line not recognized"
            if problem:
                problems.append(f"p.{page.page_number}: {problem}: {line}")

    if [t.section for t in totals] != [*sections, None]:
        problems.append("the report must have one subtotal per section, then a portfolio total")
    if problems:
        raise ValueError(f"{pages[0].source_file}:\n" + "\n".join(problems))
    return positions, totals

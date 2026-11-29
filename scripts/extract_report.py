"""Extract page 1 of the Q2 2026 report and print a short summary."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.extract import extract_page, load_prompt, make_client  # noqa: E402
from src.ingest import read_pages  # noqa: E402

PDF_PATH = ROOT / "data" / "raw" / "operf_pe_2026Q2.pdf"
PROMPT_PATH = ROOT / "prompts" / "extract_v1.md"


def main() -> None:
    pages = read_pages(PDF_PATH)
    positions = extract_page(pages[0], make_client(), load_prompt(PROMPT_PATH))
    print(f"{len(positions)} positions on page 1")
    for position in positions[:5]:
        print(f"- {position.fund_name}")

    by_name = {p.fund_name: p for p in positions}

    checks = [
        ("BDCM Opportunity Fund", "nav_musd", -3.5),
        ("Advent Global Technology III", "tvpi_reported", None),
        ("Advent Global Technology III", "irr_reported_pct", None),
        ("Alpine Investors IX", "tvpi_reported", 1.03),
        ("Alpine Investors IX", "irr_reported_pct", None),
        ("Arsenal Capital Partners Growth", "irr_reported_pct", -24.8),
        ("Avista Capital Partners III", "irr_reported_pct", 0.0),
        ("Apax IX", "sold_secondary", True),
        ("Apax VIII USD", "sold_secondary", False),
    ]

    for name, field, expected in checks:
        actual = getattr(by_name[name], field) if name in by_name else "MISSING"
        status = "OK " if actual == expected else "KO "
        print(f"{status} {name}: {field} = {actual} (expected {expected})")

    sold = [p.fund_name for p in positions if p.sold_secondary]
    print(f"\n{len(sold)} funds with an asterisk on page 1 (expected 12)")

if __name__ == "__main__":
    main()

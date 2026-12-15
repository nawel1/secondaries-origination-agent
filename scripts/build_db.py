"""Build data/portfolio.db from the OPERF reports in data/raw/operf/ and the WSIB reports
listed below.

Run from the project root: python -m scripts.build_db
"""

import csv
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from src.checks import check_position, check_totals, count_fund_rows, expected_as_of
from src.classify import CACHE_PATH as PROFILES_CACHE_PATH
from src.classify import OTHER_LP_CACHE_PATH
from src.db import (
    create_schema,
    insert_allocation,
    insert_extraction_run,
    insert_fund_match,
    insert_fund_profile,
    insert_other_lp_fund,
    insert_other_lp_position,
    insert_position,
    insert_rejected_row,
    insert_source_page,
    needs_review,
)
from src.extract import (
    DEFAULT_MODEL,
    extract_page_with_usage,
    load_prompt,
    make_client,
    operf_totals,
)
from src.ingest import read_pages
from src.manager_filter import read_aliases, read_managers
from src.matching import CACHE_PATH as MATCHES_CACHE_PATH
from src.matching import decide_matches, read_cache
from src.other_lp import group_funds
from src.profiles import apply_corrections, corrected_fields
from src.schemas import FundProfile, Position, ReportPage
from src.wsib import WSIB_ROW_RE, extract_wsib

RAW_DIR = Path("data/raw/operf")
WSIB_PATHS = [Path("data/raw/wsib/wsib_2026Q2.pdf")]
INTERIM_DIR = Path("data/interim")
DB_PATH = Path("data/portfolio.db")
PROMPT_PATH = Path("prompts/extract_v1.md")
ALLOCATION_PATH = Path("config/allocation.csv")
ALIASES_PATH = Path("config/fund_aliases.csv")
CORRECTIONS_PATH = Path("data/eval/fund_profiles_corrections.csv")
MATCH_CORRECTIONS_PATH = Path("data/eval/fund_matches_corrections.csv")


def cache_path(pdf_path: Path, prompt_path: Path, model: str) -> Path:
    return INTERIM_DIR / f"{pdf_path.stem}__{prompt_path.stem}__{model}.json"


def extract_report(pages: list[ReportPage], prompt: str, model: str) -> dict:
    """Call Claude on every page; return the cache content."""
    client = make_client()
    cached_pages = []
    for page in pages:
        positions, rejected, usage = extract_page_with_usage(page, client, prompt, model)
        cached_pages.append(
            {
                "page_number": page.page_number,
                "positions": [p.model_dump(mode="json") for p in positions],
                "rejected": rejected,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
            }
        )
    return {
        "created_at": datetime.now(UTC).isoformat(),
        "model": model,
        "prompt_version": PROMPT_PATH.stem,
        "pages": cached_pages,
    }


def load_or_extract(pdf_path: Path, pages: list[ReportPage], model: str) -> tuple[dict, bool]:
    """Return (cache content, was_cached)."""
    path = cache_path(pdf_path, PROMPT_PATH, model)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")), True
    cache = extract_report(pages, load_prompt(PROMPT_PATH), model)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    return cache, False


def page_flags(page: ReportPage, rows_in_text: int, rows_extracted: int) -> list[str]:
    """Flags that apply to every position of a page."""
    flags = []
    if page.as_of != expected_as_of(page.source_file):
        flags.append("as_of_mismatch")
    if rows_in_text != rows_extracted:
        flags.append("row_count_mismatch")
    return flags


def load_report(conn: sqlite3.Connection, pdf_path: Path, model: str) -> None:
    pages = read_pages(pdf_path)
    cache, was_cached = load_or_extract(pdf_path, pages, model)
    cached_by_page = {c["page_number"]: c for c in cache["pages"]}
    n_rejected = n_review = tokens_in = tokens_out = 0
    all_positions: list[Position] = []

    for page in pages:
        cached = cached_by_page[page.page_number]
        positions = [Position.model_validate(p) for p in cached["positions"]]
        rows_in_text = count_fund_rows(page)
        insert_source_page(conn, page, rows_in_text, len(positions))
        extra_flags = page_flags(page, rows_in_text, len(positions))
        for position in positions:
            flags = check_position(position) + extra_flags
            insert_position(conn, position, flags)
            n_review += needs_review(flags)
        for r in cached["rejected"]:
            insert_rejected_row(conn, page.source_file, page.page_number, r["row"], r["error"])
        all_positions += positions
        n_rejected += len(cached["rejected"])
        tokens_in += cached["input_tokens"]
        tokens_out += cached["output_tokens"]

    insert_extraction_run(
        conn, pdf_path.name, cache["model"], cache["prompt_version"],
        tokens_in, tokens_out, cache["created_at"],
    )
    tokens = "cached" if was_cached else f"{tokens_in} in / {tokens_out} out tokens"
    print(
        f"{pdf_path.name}: {len(all_positions)} positions, {n_rejected} rejected, "
        f"{n_review} to_review, {tokens}"
    )
    totals = operf_totals(pages)
    for message in check_totals(all_positions, totals) if totals else ["no printed total found"]:
        print(f"  WARNING {pdf_path.name}: {message}")


def read_wsib(pdf_path: Path) -> tuple[list[ReportPage], list[Position]]:
    """Parse and check one WSIB report; raise ValueError if anything is wrong.

    The parser is free to rerun, so unlike OPERF nothing is kept for review.
    """
    pages = read_pages(pdf_path)
    positions, totals = extract_wsib(pages)
    problems = check_totals(positions, totals)
    for page in pages:
        n_rows = sum(p.source_page == page.page_number for p in positions)
        rows_in_text = count_fund_rows(page, WSIB_ROW_RE)
        if n_rows or rows_in_text:
            problems += [f"p.{page.page_number}: {f}"
                         for f in page_flags(page, rows_in_text, n_rows)]
    problems += [f"{p.fund_name}: tvpi_mismatch" for p in positions
                 if "tvpi_mismatch" in check_position(p)]
    if problems:
        raise ValueError(f"{pdf_path.name}:\n" + "\n".join(problems))
    return pages, positions


def check_allocation_dates(pdf_paths: list[Path], wsib_paths: list[Path], csv_path: Path) -> None:
    """Raise ValueError if an allocation row is missing: the score would silently use an
    older one.

    WSIB needs a row for its own reports and for every later OPERF report, which can rank WSIB
    from an older report: its target changes every year.
    """
    with csv_path.open(encoding="utf-8", newline="") as f:
        known = {(row["lp"].strip(), row["as_of"].strip()) for row in csv.DictReader(f)}
    needed = [("OPERF", p) for p in pdf_paths] + [("WSIB", p) for p in wsib_paths]
    if wsib_paths:
        first = min(expected_as_of(p.name) for p in wsib_paths)
        needed += [("WSIB", p) for p in pdf_paths if expected_as_of(p.name) > first]
    missing = [(lp, p.name) for lp, p in needed
               if (lp, expected_as_of(p.name).isoformat()) not in known]
    if missing:
        rows = ", ".join(f"{lp} {expected_as_of(name)} ({name})" for lp, name in missing)
        raise ValueError(f"{csv_path}: no allocation row for {rows}. Add it, then run build_db.")


def load_allocation(conn: sqlite3.Connection, csv_path: Path) -> None:
    with csv_path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            insert_allocation(conn, {k.strip(): v.strip() or None for k, v in row.items()})


def apply_fund_aliases(conn: sqlite3.Connection, csv_path: Path) -> None:
    """Replace old fund keys (e.g. after a fund rename) with their alias target.

    Raises ValueError if a row does not have exactly 2 columns, or if a target
    fund_key is not in positions after aliasing.
    """
    with csv_path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    for line, row in enumerate(rows, 1):
        if len(row) != 2:
            raise ValueError(f"{csv_path} line {line}: expected 2 columns, got {len(row)}: {row}")
    targets = []
    for old, new in rows[1:]:
        old, new = old.strip(), new.strip()
        conn.execute("UPDATE positions SET fund_key = ? WHERE fund_key = ?", (new, old))
        targets.append(new)
    for new in targets:
        if not conn.execute("SELECT 1 FROM positions WHERE fund_key = ?", (new,)).fetchone():
            raise ValueError(f"{csv_path}: alias target {new!r} not found in positions")


def load_fund_profiles(
    conn: sqlite3.Connection, cache_paths: list[Path], corrections_path: Path
) -> None:
    """Insert cached profiles (OPERF funds, funds only another LP holds), corrections applied."""
    profiles = [FundProfile.model_validate(p) for path in cache_paths if path.exists()
                for p in json.loads(path.read_text(encoding="utf-8"))["profiles"]]
    with corrections_path.open(encoding="utf-8", newline="") as f:
        corrections = list(csv.DictReader(f))
    n_corrected = 0
    for original, profile in zip(profiles, apply_corrections(profiles, corrections), strict=True):
        fields = corrected_fields(original, profile)
        insert_fund_profile(conn, profile, fields)
        n_corrected += bool(fields)
    print(f"fund_profiles: {len(profiles)} rows, {n_corrected} funds corrected")
    stored = read_managers(conn)
    # An ambiguous alias can also name a manager that is not stored.
    if unused := sorted({", ".join(m) for m in read_aliases().values() if m and not stored & {*m}}):
        print(f"  WARNING manager_aliases.csv, no such manager: {', '.join(unused)}")


def load_fund_matches(
    conn: sqlite3.Connection, cache_path: Path, corrections_path: Path
) -> None:
    """Match the funds of the other LPs, with Claude's cached answers and the corrections."""
    decided, pending = decide_matches(conn, read_cache(cache_path), corrections_path)
    for row in decided:
        insert_fund_match(conn, row)
    n_matched = sum(row["fund_key"] is not None for row in decided)
    print(f"fund_matches: {len(decided)} funds decided, {n_matched} also held by OPERF")
    if pending:
        print(f"  WARNING {len(pending)} funds to match: run scripts.match_funds, then build_db")


def load_other_lp_funds(conn: sqlite3.Connection) -> None:
    """Group the positions of the other LPs by fund. Needs fund_matches; a fund still to be
    matched is left out. Needs fund_profiles for its warning."""
    conn.row_factory = sqlite3.Row
    vintages = {r["fund_key"]: r["vintage"]
                for r in conn.execute("SELECT fund_key, vintage FROM fund_latest")}
    reports = conn.execute("SELECT DISTINCT lp, as_of FROM other_lp_positions").fetchall()
    for lp, as_of in reports:
        rows = [dict(r) for r in conn.execute(
            "SELECT o.*, m.fund_key, m.match_type FROM other_lp_positions o "
            "JOIN fund_matches m ON m.lp = o.lp AND m.fund_name = o.fund_name "
            "WHERE o.lp = ? AND o.as_of = ? ORDER BY o.id", (lp, as_of))]
        funds = group_funds(rows, vintages)
        for fund in funds:
            insert_other_lp_fund(conn, fund)
        print(f"other_lp_funds: {lp} {as_of}, {len(rows)} rows -> {len(funds)} funds, "
              f"{sum(f['held_by_operf'] for f in funds)} also held by OPERF")
        known = {r[0] for r in conn.execute("SELECT fund_key FROM fund_profiles")}
        if n_new := sum(f["fund_key"] not in known for f in funds):
            print(f"  WARNING {n_new} funds to classify, {lp} cannot be scored: run "
                  "scripts.classify_other_lp, then build_db")
        undated = [f["fund_name"] for f in funds if f["vintage"] is None and f["nav_musd"] > 0]
        if undated:
            print(f"  WARNING no vintage, cannot be ranked: {', '.join(undated)}")


def main() -> None:
    pdf_paths = sorted(RAW_DIR.glob("*.pdf"))
    # Before any API call or table drop:
    check_allocation_dates(pdf_paths, WSIB_PATHS, ALLOCATION_PATH)
    wsib_reports = [read_wsib(path) for path in WSIB_PATHS]
    conn = sqlite3.connect(DB_PATH)
    with conn:
        create_schema(conn)
        for pdf_path in pdf_paths:
            load_report(conn, pdf_path, DEFAULT_MODEL)
        for pages, positions in wsib_reports:
            for page in pages:
                n_rows = sum(p.source_page == page.page_number for p in positions)
                insert_source_page(conn, page, n_rows, n_rows)
            for position in positions:
                insert_other_lp_position(conn, position)
            print(f"{pages[0].source_file}: {len(positions)} positions, totals match")
        apply_fund_aliases(conn, ALIASES_PATH)
        load_fund_profiles(conn, [PROFILES_CACHE_PATH, OTHER_LP_CACHE_PATH], CORRECTIONS_PATH)
        load_fund_matches(conn, MATCHES_CACHE_PATH, MATCH_CORRECTIONS_PATH)
        load_other_lp_funds(conn)
        load_allocation(conn, ALLOCATION_PATH)
    conn.close()
    print(f"Database written to {DB_PATH}")


if __name__ == "__main__":
    main()

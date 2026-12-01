"""Extract one quarterly report and save its positions to JSON."""

import json
from pathlib import Path

from src.extract import extract_page_with_usage, load_prompt, make_client
from src.ingest import read_pages

PDF_PATH = Path("data/raw/operf_pe_2026Q2.pdf")
PROMPT_PATH = Path("prompts/extract_v1.md")
OUTPUT_PATH = Path("data/interim/operf_pe_2026Q2_positions.json")


def main() -> None:
    client = make_client()
    prompt = load_prompt(PROMPT_PATH)
    positions, tokens_in, tokens_out = [], 0, 0

    for page in read_pages(PDF_PATH):
        page_positions, rejected, usage = extract_page_with_usage(page, client, prompt)
        positions.extend(page_positions)
        tokens_in += usage.input_tokens
        tokens_out += usage.output_tokens
        print(
            f"page {page.page_number}: {len(page_positions)} positions, "
            f"{len(rejected)} rejected"
        )

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    data = [p.model_dump(mode="json") for p in positions]
    OUTPUT_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"{len(positions)} positions saved, {tokens_in} input / {tokens_out} output tokens")


if __name__ == "__main__":
    main()

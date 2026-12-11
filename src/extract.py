"""Extract fund rows from report pages with Claude structured outputs."""

from pathlib import Path

from anthropic import Anthropic
from anthropic.types import Usage
from dotenv import load_dotenv
from pydantic import ValidationError

from src.schemas import ExtractedPage, Position, ReportPage

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 16000


def make_client() -> Anthropic:
    """Load .env into the environment; the SDK reads ANTHROPIC_API_KEY from it."""
    load_dotenv()
    return Anthropic(max_retries=3, timeout=60.0)


def load_prompt(path: Path) -> str:
    """Read a prompt file as UTF-8 text."""
    return path.read_text(encoding="utf-8")


def extract_page(
    page: ReportPage, client: Anthropic, prompt: str, model: str = DEFAULT_MODEL
) -> list[Position]:
    """Extract all fund rows from one page and attach the page's source fields."""
    positions, _, _ = extract_page_with_usage(page, client, prompt, model)
    return positions


def extract_page_with_usage(
    page: ReportPage, client: Anthropic, prompt: str, model: str = DEFAULT_MODEL
) -> tuple[list[Position], list[dict], Usage]:
    """Return valid positions, rejected rows ({"row", "error"}) and token usage."""
    if page.as_of is None:
        raise ValueError(f"{page.source_file} page {page.page_number}: no 'As of' date")

    response = client.messages.parse(
        model=model,
        max_tokens=MAX_TOKENS,
        system=prompt,
        messages=[{"role": "user", "content": page.text}],
        output_format=ExtractedPage,
    )
    extracted = response.parsed_output
    if extracted is None:
        raise ValueError(
            f"{page.source_file} page {page.page_number}: no parsed output "
            f"(stop_reason={response.stop_reason})"
        )

    positions: list[Position] = []
    rejected: list[dict] = []
    for row in extracted.positions:
        try:
            positions.append(
                Position(
                    **row.model_dump(),
                    as_of=page.as_of,
                    source_file=page.source_file,
                    source_page=page.page_number,
                )
            )
        except ValidationError as e:
            error = "; ".join(err["msg"] for err in e.errors())
            rejected.append({"row": row.model_dump(), "error": error})
    return positions, rejected, response.usage

"""Classify funds from their names with Claude structured outputs."""

from pathlib import Path

from anthropic import Anthropic
from anthropic.types import Usage

from src.schemas import ClassifiedFunds, FundProfile

MAX_TOKENS = 16000
PROMPT_PATH = Path("prompts/classify_v3.md")
MODEL = "claude-sonnet-5-5"
# Fixed file, whatever the prompt version: classified funds are kept, only new ones are sent.
CACHE_PATH = Path("data/interim/fund_profiles__classify_v2__claude-sonnet-5-5.json")
# Funds of other LPs that OPERF does not hold: another input format, and raw answers kept apart.
OTHER_LP_PROMPT_PATH = Path("prompts/classify_v4.md")
OTHER_LP_CACHE_PATH = Path(f"data/interim/fund_profiles__{OTHER_LP_PROMPT_PATH.stem}__{MODEL}.json")


def line_key(line: str) -> str:
    """fund_key from a 'fund_key | fund_name | vintage' line."""
    return line.split("|", 1)[0].strip()


def classify_batch(
    lines: list[str], client: Anthropic, prompt: str, model: str
) -> list[FundProfile]:
    """Classify one batch of funds; the returned fund_keys must match the input."""
    return request_profiles("\n".join(lines), [line_key(line) for line in lines],
                            client, prompt, model)[0]


def other_lp_message(known_series: list[tuple[str, str]], funds: list[dict]) -> str:
    """Input of classify_v4: (manager, series) already classified, then the funds."""
    known = [f"{manager} | {series}" for manager, series in known_series]
    lines = [f"{f['fund_key']} | {f['fund_name']} | {f['vintage'] or 'unknown'} | {f['section']}"
             for f in funds]
    return "\n".join(["Known series:", *known, "", "Funds to classify:", *lines])


def request_profiles(
    content: str, fund_keys: list[str], client: Anthropic, prompt: str, model: str
) -> tuple[list[FundProfile], Usage]:
    """One call; the returned fund_keys must be exactly those asked for."""
    response = client.messages.parse(
        model=model,
        max_tokens=MAX_TOKENS,
        system=prompt,
        messages=[{"role": "user", "content": content}],
        output_format=ClassifiedFunds,
    )
    if response.parsed_output is None:
        raise ValueError(f"no parsed output (stop_reason={response.stop_reason})")
    funds = response.parsed_output.funds

    expected = sorted(fund_keys)
    returned = sorted(f.fund_key for f in funds)
    if returned != expected:
        missing = sorted(set(expected) - set(returned))
        extra = sorted(set(returned) - set(expected))
        raise ValueError(f"fund_keys do not match input: missing={missing}, extra={extra}")
    return funds, response.usage

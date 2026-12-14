"""Classify funds from their names with Claude structured outputs."""

from pathlib import Path

from anthropic import Anthropic

from src.schemas import ClassifiedFunds, FundProfile

MAX_TOKENS = 16000
PROMPT_PATH = Path("prompts/classify_v3.md")
MODEL = "claude-sonnet-5-5"
# Fixed file, whatever the prompt version: classified funds are kept, only new ones are sent.
CACHE_PATH = Path("data/interim/fund_profiles__classify_v2__claude-sonnet-5-5.json")
# Raw answers for the funds of other LPs that OPERF does not hold.
OTHER_LP_CACHE_PATH = Path(f"data/interim/fund_profiles__classify_v4__{MODEL}.json")


def line_key(line: str) -> str:
    """fund_key from a 'fund_key | fund_name | vintage' line."""
    return line.split("|", 1)[0].strip()


def classify_batch(
    lines: list[str], client: Anthropic, prompt: str, model: str
) -> list[FundProfile]:
    """Classify one batch of funds; the returned fund_keys must match the input."""
    response = client.messages.parse(
        model=model,
        max_tokens=MAX_TOKENS,
        system=prompt,
        messages=[{"role": "user", "content": "\n".join(lines)}],
        output_format=ClassifiedFunds,
    )
    if response.parsed_output is None:
        raise ValueError(f"no parsed output (stop_reason={response.stop_reason})")
    funds = response.parsed_output.funds

    expected = sorted(line_key(line) for line in lines)
    returned = sorted(f.fund_key for f in funds)
    if returned != expected:
        missing = sorted(set(expected) - set(returned))
        extra = sorted(set(returned) - set(expected))
        raise ValueError(f"fund_keys do not match input: missing={missing}, extra={extra}")
    return funds

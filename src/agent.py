"""Agent run: parse the mandate, rank the candidates in code, then let Claude comment."""

import json
import sqlite3
import time
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from anthropic import Anthropic, APIError
from pydantic import BaseModel, Field

from src.db import latest_report_date
from src.extract import DEFAULT_MODEL, load_prompt
from src.fund_filter import read_funds, resolve_funds
from src.manager_filter import read_aliases, read_managers, resolve_managers
from src.schemas import Mandate
from src.scoring import MIN_NAV_MUSD
from src.tools import (
    ALL_LPS,
    MANAGER_HISTORY_TOOL,
    ManagerHistoryInput,
    get_manager_history,
    lp_reports,
    score_positions,
)

MANDATE_PROMPT_PATH = Path("prompts/mandate_v7.md")
AGENT_PROMPT_PATH = Path("prompts/agent_v7.md")
MAX_TOKENS = 4096
TOP_N = 10  # funds returned by the ranking

# USD per million tokens: (input, output), standard API list prices. Check them again before
# quoting a cost.
# Haiku 5.5 has a higher tier for requests above 100k input tokens; no call in this project
# reaches it (current agent runs: at most about 25k input tokens over all their calls).
PRICES_SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing"
PRICES_AS_OF = "2026-12-19"
PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
COST_NOTE = (f"Costs are indicative: token counts at the list prices in src/agent.py, as of "
             f"{PRICES_AS_OF} ({PRICES_SOURCE}).")

# Mandate fields that do not filter positions; every other field is a filter.
NON_FILTER_FIELDS = frozenset({"unsupported_criteria"})
FILTER_FIELDS = tuple(f for f in Mandate.model_fields if f not in NON_FILTER_FIELDS)

NO_CANDIDATE_ANSWER = (
    f"No matching candidate: no unsold position with a NAV of at least ${MIN_NAV_MUSD:g}M "
    "meets the criteria applied."
)


NO_REPORT_ANSWER = "No report of {lps} on or before {as_of}: nothing to rank."


class AgentStep(BaseModel):
    """One recorded call: the ranking made by the code, or a tool call made by the model."""

    name: str
    input: dict
    output: Any = None
    error: str | None = None
    duration_s: float


class AgentRun(BaseModel):
    run_id: str
    started_at: datetime
    model: str
    mandate_text: str
    mandate: Mandate | None = None
    as_of: date | None = None
    status: Literal["ok", "max_steps", "error", "no_criteria"] = "ok"
    answer: str = ""
    error: str | None = None
    # Prompts in force, also for a run that stopped before using them.
    mandate_prompt: str | None = None
    agent_prompt: str | None = None
    steps: list[AgentStep] = Field(default_factory=list)
    n_model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    duration_s: float = 0.0


def parse_mandate(
    text: str, client: Anthropic, model: str, prompt_path: Path = MANDATE_PROMPT_PATH
) -> tuple[Mandate, Any]:
    """Structured Mandate from the buyer's text; returns (mandate, usage)."""
    response = client.messages.parse(
        model=model,
        max_tokens=MAX_TOKENS,
        system=load_prompt(prompt_path),
        messages=[{"role": "user", "content": text}],
        output_format=Mandate,
    )
    if response.parsed_output is None:
        raise ValueError(f"mandate not parsed (stop_reason={response.stop_reason})")
    mandate = response.parsed_output
    # The schema accepts "other" only so that older runs load: no buyer asks for it.
    if "other" in mandate.regions + mandate.exclude_regions:
        raise ValueError('mandate parsed with region "other", which is not a buyer criterion')
    return mandate, response.usage


def has_applicable_criteria(mandate: Mandate) -> bool:
    """True if at least one filter field is set."""
    return any(getattr(mandate, f) not in (None, []) for f in FILTER_FIELDS)


def no_criteria_answer(mandate: Mandate, reason: str = "No criterion of this mandate can be "
                       "applied by this tool") -> str:
    text = f"{reason}, so no search was run."
    if not mandate.unsupported_criteria:
        return text + " The mandate contains no criterion."
    return text + "\n\nUnsupported criteria:\n" + "\n".join(
        f"- {c}" for c in mandate.unsupported_criteria
    )


def first_message(mandate: Mandate, as_of: date, ranking: dict,
                  funds_asked: dict[str, dict[str, str]] | None = None) -> str:
    # The model reads the names of the funds, not their keys.
    mandate = mandate.model_copy(update={"include_funds": [
        (funds_asked or {}).get(k, {"name": k})["name"] for k in mandate.include_funds]})
    unsupported = "\n".join(f"- {c}" for c in mandate.unsupported_criteria) or "none"
    return (
        f"Report date (as_of): {as_of.isoformat()}\n\n"
        f"Mandate:\n{mandate.model_dump_json(indent=2)}\n\n"
        f"Unsupported criteria:\n{unsupported}\n\n"
        f"Ranking:\n{json.dumps(ranking)}"
    )


def _text(content: list) -> str:
    return "\n".join(b.text for b in content if b.type == "text").strip()


def _record(name: str, tool_input: dict, call: Callable[[], Any]) -> AgentStep:
    """Run one call; an error is recorded in the step, never raised."""
    start = time.perf_counter()
    output = error = None
    try:
        output = call()
    except Exception as e:  # noqa: BLE001 - the run never crashes on a tool
        error = f"{type(e).__name__}: {e}"
    return AgentStep(name=name, input=tool_input, output=output, error=error,
                     duration_s=time.perf_counter() - start)


def _rank(conn: sqlite3.Connection, mandate: Mandate, as_of: date, lps: Sequence[str],
          managers_asked: dict[str, str], funds_asked: dict[str, dict[str, str]]) -> AgentStep:
    """Rank the candidates with the parsed mandate and the run's report date."""
    tool_input = {"mandate": mandate.model_dump(), "as_of": as_of.isoformat(), "top_n": TOP_N,
                  "lps": list(lps),
                  **({"managers_asked": managers_asked} if managers_asked else {}),
                  **({"funds_asked": funds_asked} if funds_asked else {})}
    return _record("score_positions", tool_input,
                   lambda: score_positions(conn, mandate, as_of, TOP_N, lps))


def _manager_history(conn: sqlite3.Connection, block: Any, lps: Sequence[str], as_of: date
                     ) -> dict:
    if block.name != MANAGER_HISTORY_TOOL["name"]:
        raise ValueError(f"unknown tool: {block.name!r}")
    manager = ManagerHistoryInput.model_validate(block.input).manager
    return get_manager_history(conn, manager, lps, as_of)


def _tool_result(block: Any, step: AgentStep) -> dict:
    """tool_result block sent back to the model."""
    result = {"type": "tool_result", "tool_use_id": block.id}
    if step.error:
        return {**result, "content": step.error, "is_error": True}
    return {**result, "content": json.dumps(step.output)}


def cost_usd(model: str, input_tokens: int, output_tokens: int,
             prices: dict[str, tuple[float, float]]) -> float | None:
    """Cost from token counts; None if the model has no price."""
    if model not in prices:
        return None
    price_in, price_out = prices[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def run_agent(
    mandate_text: str,
    client: Anthropic,
    conn: sqlite3.Connection,
    model: str = DEFAULT_MODEL,
    as_of: date | None = None,
    max_steps: int = 8,
    prices: dict[str, tuple[float, float]] = PRICES_PER_MTOK,
    lps: Sequence[str] = ALL_LPS,
) -> AgentRun:
    """Run the agent on one mandate. Always returns an AgentRun, even on failure.

    lps: LPs whose positions are ranked.
    """
    start = time.perf_counter()
    run = AgentRun(run_id=uuid4().hex, started_at=datetime.now(UTC), model=model,
                   mandate_text=mandate_text, mandate_prompt=MANDATE_PROMPT_PATH.stem,
                   agent_prompt=AGENT_PROMPT_PATH.stem)

    def add_usage(usage: Any) -> None:
        run.input_tokens += usage.input_tokens
        run.output_tokens += usage.output_tokens

    run_date = as_of or latest_report_date(conn)
    if not any(lp_reports(conn, run_date)[lp] for lp in lps):  # before any paid call
        run.as_of = run_date
        run.answer = NO_REPORT_ANSWER.format(lps=" or ".join(lps), as_of=run_date)
        return _finish(run, model, prices, start)
    try:
        run.mandate, usage = parse_mandate(mandate_text, client, model)
        add_usage(usage)
        wanted = run.mandate.include_managers + run.mandate.include_funds
        run.mandate, managers_asked = resolve_managers(
            run.mandate, read_managers(conn), read_aliases())
        run.mandate, funds_asked = resolve_funds(run.mandate, read_funds(conn))
        if wanted and not run.mandate.include_managers + run.mandate.include_funds:
            # Nothing of what was asked for by name: never search the rest instead.
            run.status = "no_criteria"
            run.answer = no_criteria_answer(
                run.mandate, "None of the managers or funds asked for could be matched")
            return _finish(run, model, prices, start)
        if not has_applicable_criteria(run.mandate):
            # Never widen the mandate into an unfiltered search.
            run.status = "no_criteria"
            run.answer = no_criteria_answer(run.mandate)
            return _finish(run, model, prices, start)
        run.as_of = run_date
        ranking = _rank(conn, run.mandate, run.as_of, lps, managers_asked, funds_asked)
        run.steps.append(ranking)
        if ranking.error:
            run.status, run.error = "error", ranking.error
            return _finish(run, model, prices, start)
        if not ranking.output["total_candidates"]:
            run.answer = NO_CANDIDATE_ANSWER
            if run.mandate.include_managers:
                run.answer += f" Managers: {', '.join(run.mandate.include_managers)}."
            for key, status in ranking.output.get("fund_status", {}).items():
                held = ", ".join(f"{lp}: {s}" for lp, s in status.items())
                run.answer += f" {funds_asked[key]['name']} ({held})."
            return _finish(run, model, prices, start)
        system = load_prompt(AGENT_PROMPT_PATH)
        messages: list[dict] = [
            {"role": "user", "content": first_message(
                run.mandate, run.as_of, ranking.output, funds_asked)}
        ]
        while True:
            response = client.messages.create(
                model=model, max_tokens=MAX_TOKENS, system=system,
                tools=[MANAGER_HISTORY_TOOL], messages=messages,
            )
            run.n_model_calls += 1
            add_usage(response.usage)
            if response.stop_reason != "tool_use":
                run.answer = _text(response.content)
                break
            if run.n_model_calls >= max_steps:
                run.status = "max_steps"
                run.answer = _text(response.content)
                break
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in response.content:
                if block.type == "tool_use":
                    step = _record(block.name, block.input,
                                   lambda block=block: _manager_history(
                                       conn, block, lps, run.as_of))
                    run.steps.append(step)
                    results.append(_tool_result(block, step))
            messages.append({"role": "user", "content": results})
    except (APIError, ValueError) as e:
        run.status = "error"
        run.error = f"{type(e).__name__}: {e}"

    return _finish(run, model, prices, start)


def _finish(run: AgentRun, model: str, prices: dict[str, tuple[float, float]],
            start: float) -> AgentRun:
    run.cost_usd = cost_usd(model, run.input_tokens, run.output_tokens, prices)
    run.duration_s = time.perf_counter() - start
    return run

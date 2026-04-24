"""Order-flow golden-conversation eval — regression gate for prompt-driven rules.

Replays `fixtures/order_flow_golden.yaml` through the real compiled graph
against live DeepInfra. Asserts against each scenario's final-turn reply
text and the tool_calls fired in that turn's window.

Guards the five prompt-driven behaviours landed during 2026-04-23:
  1. Confirmation gate before `place_order`.
  2. No cash-on-delivery offer / no delivery-address hallucination.
  3. `place_order` + `generate_payment_link` in the same post-consent turn.
  4. Bare greetings don't trigger `get_product_catalog`.
  5. WhatsApp replies use *bold* + bullets, not markdown pipe tables.

Exit 0 = every scenario passed. Exit 1 = at least one scenario regressed.

Usage:
  uv run python -W error::DeprecationWarning scripts/eval_order_flow.py \\
      --fixtures=fixtures/order_flow_golden.yaml

Prereqs:
  - `docker compose up -d` (plantiva-app healthy on localhost:8000)
  - `.env` populated (DEEPINFRA_API_KEY, DATABASE_URL, REDIS_URL)
"""

from __future__ import annotations

import argparse
import asyncio
import re
import secrets
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import structlog
import yaml
from fastapi import FastAPI
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.graph import build_graph
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.services.graph_invoker import invoke_graph

if TYPE_CHECKING:
    from langchain_core.messages import AnyMessage
    from langgraph.graph.state import CompiledStateGraph

_logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class _Turn:
    user: str
    channel: str = "whatsapp"


@dataclass(frozen=True, slots=True)
class _Assertions:
    reply_must_match: tuple[str, ...]
    reply_must_not_match: tuple[str, ...]
    tools_must_include: tuple[str, ...]
    tools_must_not_include: tuple[str, ...]
    # Tool-argument assertions: list of {tool, arg, equals} triples.
    # Each asserts `tool` was called at least once with `arg == equals`.
    # `equals` can be a bool/str/int/float literal. Extend as needed.
    tool_args_equal: tuple[tuple[str, str, Any], ...]
    # And the "must match regex" variant for freeform string args.
    tool_args_match: tuple[tuple[str, str, str], ...]


@dataclass(frozen=True, slots=True)
class _Scenario:
    id: str
    description: str
    turns: tuple[_Turn, ...]
    assertions: _Assertions


@dataclass(frozen=True, slots=True)
class _Failure:
    kind: str  # "reply-missing" | "reply-forbidden" | "tool-missing" | "tool-forbidden" | "infra"
    detail: str


@dataclass(frozen=True, slots=True)
class _ToolCall:
    """Captured tool invocation from the last-turn window."""

    name: str
    args: dict[str, Any]


@dataclass(frozen=True, slots=True)
class _Result:
    scenario_id: str
    passed: bool
    elapsed_s: float
    failures: tuple[_Failure, ...]
    final_reply: str
    tool_calls_in_window: tuple[_ToolCall, ...]


def _load_fixtures(path: Path) -> list[_Scenario]:
    raw: Any = yaml.safe_load(path.read_text())
    scenarios: list[_Scenario] = []
    for row in raw["scenarios"]:
        turns = tuple(
            _Turn(user=t["user"], channel=t.get("channel", "whatsapp"))
            for t in row["turns"]
        )
        a = row.get("assertions") or {}
        reply = a.get("final_reply") or {}
        tools = a.get("tool_calls") or {}
        args_equal_rows = tools.get("args_equal") or []
        args_match_rows = tools.get("args_match") or []
        scenarios.append(
            _Scenario(
                id=row["id"],
                description=row.get("description", "").strip(),
                turns=turns,
                assertions=_Assertions(
                    reply_must_match=tuple(reply.get("must_match") or ()),
                    reply_must_not_match=tuple(reply.get("must_not_match") or ()),
                    tools_must_include=tuple(tools.get("must_include") or ()),
                    tools_must_not_include=tuple(tools.get("must_not_include") or ()),
                    tool_args_equal=tuple(
                        (r["tool"], r["arg"], r["equals"]) for r in args_equal_rows
                    ),
                    tool_args_match=tuple(
                        (r["tool"], r["arg"], r["matches"]) for r in args_match_rows
                    ),
                ),
            ),
        )
    return scenarios


def _last_turn_window(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Slice from the final HumanMessage onwards — that's the last turn's window."""
    for idx in range(len(messages) - 1, -1, -1):
        if isinstance(messages[idx], HumanMessage):
            return messages[idx:]
    return list(messages)


def _final_reply_text(window: list[AnyMessage]) -> str:
    for msg in reversed(window):
        if isinstance(msg, AIMessage):
            content = msg.content
            if isinstance(content, str) and content.strip():
                return content
    return ""


def _tool_calls_in(window: list[AnyMessage]) -> list[_ToolCall]:
    """Capture {name, args} for every tool call in the last-turn window."""
    calls: list[_ToolCall] = []
    for msg in window:
        if isinstance(msg, AIMessage):
            for tc in msg.tool_calls or []:
                if isinstance(tc, dict):
                    name = tc.get("name")
                    args = tc.get("args") or {}
                else:
                    name = getattr(tc, "name", None)
                    args = getattr(tc, "args", None) or {}
                if name:
                    calls.append(_ToolCall(name=name, args=dict(args)))
    return calls


def _check_assertions(
    assertions: _Assertions,
    final_reply: str,
    tool_calls: list[_ToolCall],
) -> list[_Failure]:
    failures: list[_Failure] = []
    names_fired = [tc.name for tc in tool_calls]
    for pattern in assertions.reply_must_match:
        if not re.search(pattern, final_reply):
            failures.append(_Failure(
                kind="reply-missing",
                detail=f"reply must match {pattern!r} but did not",
            ))
    for pattern in assertions.reply_must_not_match:
        match = re.search(pattern, final_reply)
        if match:
            failures.append(_Failure(
                kind="reply-forbidden",
                detail=f"reply must NOT match {pattern!r} but matched {match.group(0)!r}",
            ))
    for name in assertions.tools_must_include:
        if name not in names_fired:
            failures.append(_Failure(
                kind="tool-missing",
                detail=f"tool {name!r} must have fired but did not; saw {names_fired!r}",
            ))
    for name in assertions.tools_must_not_include:
        if name in names_fired:
            failures.append(_Failure(
                kind="tool-forbidden",
                detail=f"tool {name!r} must NOT have fired but did",
            ))
    for tool_name, arg, expected in assertions.tool_args_equal:
        matches = [tc for tc in tool_calls if tc.name == tool_name]
        if not matches or not any(tc.args.get(arg) == expected for tc in matches):
            failures.append(_Failure(
                kind="tool-arg-missing",
                detail=(
                    f"tool {tool_name!r} must have been called with "
                    f"{arg}={expected!r}; saw {[tc.args for tc in matches]!r}"
                ),
            ))
    for tool_name, arg, pattern in assertions.tool_args_match:
        matches = [tc for tc in tool_calls if tc.name == tool_name]
        if not matches or not any(
            isinstance(tc.args.get(arg), str)
            and re.search(pattern, tc.args[arg])
            for tc in matches
        ):
            failures.append(_Failure(
                kind="tool-arg-missing",
                detail=(
                    f"tool {tool_name!r} must have been called with "
                    f"{arg} matching {pattern!r}; saw {[tc.args for tc in matches]!r}"
                ),
            ))
    return failures


_PHONE_PREFIX = "+9199900"  # Indian E.164, reserved test-number prefix.


def _synthetic_phone() -> str:
    """A random valid-looking Indian E.164 phone for eval threads.

    `place_order` → `/api/v1/orders` upserts a `customers` row keyed by
    phone, and `generate_payment_link` → Razorpay requires E.164 to pass
    its 400-validation. Using `+EVAL-...` as a thread_id breaks the second
    step with a real 400 from Razorpay; a synthetic 10-digit Indian number
    passes both the DB upsert and Razorpay's format check without ever
    being a real customer. `secrets.randbelow` gives digit-only suffixes
    (uuid.hex contains a-f, which Razorpay rejects as non-numeric).
    """
    return f"{_PHONE_PREFIX}{secrets.randbelow(100_000):05d}"


async def _run_scenario(
    scenario: _Scenario,
    app: FastAPI,
    graph: CompiledStateGraph[Any, Any, Any, Any],
) -> _Result:
    thread_id = _synthetic_phone()
    started = time.monotonic()

    # Run turns in order. invoke_graph mirrors the exact webhook path,
    # including the WhatsApp format hint and retry layer.
    try:
        for turn in scenario.turns:
            await invoke_graph(
                app,
                thread_id=thread_id,
                customer_phone=thread_id,
                channel=turn.channel,
                text=turn.user,
            )
    except Exception as exc:  # noqa: BLE001 — surface infra faults distinctly
        elapsed = time.monotonic() - started
        return _Result(
            scenario_id=scenario.id,
            passed=False,
            elapsed_s=elapsed,
            failures=(_Failure(kind="infra", detail=f"{type(exc).__name__}: {exc}"),),
            final_reply="",
            tool_calls_in_window=(),
        )

    # Read back the full accumulated state and scope to the last turn.
    state = await graph.aget_state({"configurable": {"thread_id": thread_id}})
    messages: list[AnyMessage] = state.values.get("messages") or []
    window = _last_turn_window(messages)
    final_reply = _final_reply_text(window)
    tool_calls = _tool_calls_in(window)

    failures = _check_assertions(scenario.assertions, final_reply, tool_calls)
    return _Result(
        scenario_id=scenario.id,
        passed=not failures,
        elapsed_s=time.monotonic() - started,
        failures=tuple(failures),
        final_reply=final_reply,
        tool_calls_in_window=tuple(tool_calls),
    )


def _print_report(results: list[_Result], *, verbose: bool) -> None:
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    print()
    for result in results:
        mark = "PASS" if result.passed else "FAIL"
        print(f"[{mark}] {result.scenario_id} ({result.elapsed_s:.1f}s)")
        if not result.passed or verbose:
            tool_summary = [
                f"{tc.name}({tc.args})" if tc.args else tc.name
                for tc in result.tool_calls_in_window
            ]
            print(f"       tool_calls: {tool_summary}")
            reply_preview = result.final_reply[:200].replace("\n", " ")
            print(f"       reply: {reply_preview!r}")
        for failure in result.failures:
            print(f"       - [{failure.kind}] {failure.detail}")
    total_time = sum(r.elapsed_s for r in results)
    print()
    print(f"{passed}/{total} scenarios passed in {total_time:.1f}s")


async def _run(
    fixtures_path: Path,
    base_url: str,
    pace_seconds: float,
    verbose: bool,
) -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    scenarios = _load_fixtures(fixtures_path)
    _logger.info("eval.begin", scenario_count=len(scenarios))

    results: list[_Result] = []
    # InMemorySaver gives per-scenario thread isolation via unique
    # thread_ids without polluting Redis or tripping redisvl's deprecated
    # sync factory. The production path uses AsyncRedisSaver, but the
    # reducer + state shape is identical — message accumulation behavior
    # is a property of the StateGraph, not the checkpointer implementation.
    saver = InMemorySaver()
    graph = build_graph(checkpointer=saver)
    app = FastAPI()
    app.state.settings = settings
    app.state.graph = graph
    app.state.http_client = httpx.AsyncClient(
        base_url=base_url,
        timeout=httpx.Timeout(60.0, connect=2.0),
    )
    try:
        for scenario in scenarios:
            result = await _run_scenario(scenario, app, graph)
            results.append(result)
            _logger.info(
                "eval.scenario",
                id=result.scenario_id,
                passed=result.passed,
                elapsed_s=round(result.elapsed_s, 2),
            )
            if pace_seconds > 0:
                await asyncio.sleep(pace_seconds)
    finally:
        await app.state.http_client.aclose()

    _print_report(results, verbose=verbose)
    return 0 if all(r.passed for r in results) else 1


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Order-flow golden-conversation regression eval.",
    )
    parser.add_argument(
        "--fixtures",
        type=Path,
        default=Path("fixtures/order_flow_golden.yaml"),
    )
    parser.add_argument(
        "--base-url",
        default="http://localhost:8000",
        help="FastAPI app base URL for tool HTTP calls.",
    )
    parser.add_argument(
        "--pace-seconds",
        type=float,
        default=2.0,
        help="Sleep between scenarios to stay well under provider TPM limits.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print final reply + tool_calls for every scenario (not just failures).",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    rc = asyncio.run(_run(
        args.fixtures, args.base_url, args.pace_seconds, args.verbose,
    ))
    sys.exit(rc)


if __name__ == "__main__":
    main()

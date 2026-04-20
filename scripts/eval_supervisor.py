"""Phase 2 Deliverable 5 — routing eval harness.

Replays `fixtures/supervisor_routing.yaml` against the real supervisor
(and optionally the full graph) to confirm classification accuracy.

Modes:
  --mode=routing-only   Invoke only `supervisor_node` per case. No specialists
                        fire; no checkpointer needed. Fast, network-minimal.
  --mode=e2e            Compile the full graph with an InMemorySaver and call
                        `ainvoke`. Asserts the first node visited after
                        supervisor (via Command.goto) matches `expected_route`.
                        Slower — exercises live tool bindings too.

Exit 0 = all cases passed (Phase 2 DoD item 5 green).
Exit 1 = mismatches found; report is printed before exit.

Usage:
  uv run python -W error::DeprecationWarning scripts/eval_supervisor.py \\
      --mode=routing-only --fixtures=fixtures/supervisor_routing.yaml
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx
import structlog
import yaml
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.graph import build_graph
from app.agents.nodes.supervisor import supervisor_node
from app.agents.state import PlantivaChatState
from app.core.config import get_settings
from app.core.logging import configure_logging

_logger = structlog.get_logger(__name__)

_VALID_ROUTES = frozenset({"order_agent", "faq_agent", "payment_agent", "end"})


@dataclass(frozen=True, slots=True)
class _Case:
    id: str
    input: str
    expected_route: str
    notes: str


@dataclass(frozen=True, slots=True)
class _Result:
    case_id: str
    passed: bool
    expected: str
    actual: str
    error: str | None = None


def _load_fixtures(path: Path) -> list[_Case]:
    raw: Any = yaml.safe_load(path.read_text())
    cases: list[_Case] = []
    for row in raw["cases"]:
        cases.append(
            _Case(
                id=row["id"],
                input=row["input"],
                expected_route=row["expected_route"],
                notes=row.get("notes", ""),
            ),
        )
        if row["expected_route"] not in _VALID_ROUTES:
            msg = f"{row['id']}: invalid expected_route {row['expected_route']!r}"
            raise ValueError(msg)
    return cases


def _base_state(text: str) -> PlantivaChatState:
    return {
        "messages": [HumanMessage(content=text)],
        "customer_phone": "+919999999999",
        "channel": "whatsapp",
    }


def _supervisor_config(settings: Any) -> RunnableConfig:
    config: RunnableConfig = {"configurable": {"settings": settings}}
    return config


async def _run_routing_only(case: _Case, settings: Any) -> _Result:
    try:
        command = await supervisor_node(
            _base_state(case.input),
            _supervisor_config(settings),
        )
    except Exception as exc:  # noqa: BLE001
        return _Result(case.id, False, case.expected_route, "ERROR", str(exc))

    actual = command.goto if isinstance(command.goto, str) else str(command.goto)
    # When goto=="__end__" the supervisor decided `end` (farewell).
    normalized = "end" if actual == "__end__" else actual
    return _Result(
        case.id,
        passed=normalized == case.expected_route,
        expected=case.expected_route,
        actual=normalized,
    )


async def _run_e2e(
    case: _Case, settings: Any, http_client: httpx.AsyncClient, base_url: str,
) -> _Result:
    """Invoke the compiled graph. Capture which specialist ran (if any).

    Requires the FastAPI app to be reachable at ``base_url`` — tools call
    ``/api/v1/*`` via ``http_client``. The injected ``configurable`` mirrors
    what a Phase 3 webhook handler will inject from ``app.state``.
    """
    compiled = build_graph(checkpointer=InMemorySaver())
    config: RunnableConfig = {
        "configurable": {
            "settings": settings,
            "http_client": http_client,
            "base_url": base_url,
            "internal_secret": settings.internal_shared_secret.get_secret_value(),
            "thread_id": f"eval-{case.id}",
        },
    }
    visited: list[str] = []
    try:
        async for event in compiled.astream(
            _base_state(case.input),
            config=config,
            stream_mode="updates",
        ):
            for node_name in event:
                if node_name not in visited:
                    visited.append(node_name)
    except Exception as exc:  # noqa: BLE001
        return _Result(case.id, False, case.expected_route, "ERROR", str(exc))

    actual = _infer_route(visited)
    return _Result(
        case.id,
        passed=actual == case.expected_route,
        expected=case.expected_route,
        actual=actual,
    )


def _infer_route(visited: list[str]) -> str:
    """Map the list of visited node names to the canonical route label."""
    for node in visited:
        if node in {"order_agent", "faq_agent", "payment_agent"}:
            return node
    # Supervisor alone ran → it must have returned `end`.
    return "end"


def _print_report(results: list[_Result], mode: str) -> None:
    passed = sum(1 for r in results if r.passed)
    total = len(results)
    print()
    print(f"=== Routing eval ({mode}) — {passed}/{total} passed ===")
    for r in results:
        mark = "PASS" if r.passed else "FAIL"
        detail = f"expected={r.expected} actual={r.actual}"
        extra = f"  ({r.error})" if r.error else ""
        print(f"  [{mark}] {r.case_id:24s} {detail}{extra}")
    print()


async def _run(
    fixtures_path: Path,
    mode: Literal["routing-only", "e2e"],
    base_url: str,
    pace_seconds: float,
) -> int:
    settings = get_settings()
    configure_logging(settings.log_level)

    cases = _load_fixtures(fixtures_path)
    _logger.info("eval.begin", mode=mode, case_count=len(cases))

    results: list[_Result] = []
    if mode == "routing-only":
        for case in cases:
            result = await _run_routing_only(case, settings)
            results.append(result)
            _logger.info(
                "eval.case",
                id=result.case_id,
                passed=result.passed,
                expected=result.expected,
                actual=result.actual,
            )
            if pace_seconds > 0:
                await asyncio.sleep(pace_seconds)
    else:
        async with httpx.AsyncClient(
            base_url=base_url,
            timeout=httpx.Timeout(15.0, connect=2.0),
        ) as http_client:
            for case in cases:
                result = await _run_e2e(case, settings, http_client, base_url)
                results.append(result)
                _logger.info(
                    "eval.case",
                    id=result.case_id,
                    passed=result.passed,
                    expected=result.expected,
                    actual=result.actual,
                )
                if pace_seconds > 0:
                    await asyncio.sleep(pace_seconds)

    _print_report(results, mode)
    return 0 if all(r.passed for r in results) else 1


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Supervisor routing eval harness.",
    )
    parser.add_argument(
        "--mode",
        choices=["routing-only", "e2e"],
        default="routing-only",
    )
    parser.add_argument(
        "--fixtures",
        type=Path,
        default=Path("fixtures/supervisor_routing.yaml"),
    )
    parser.add_argument(
        "--base-url",
        default="http://localhost:8000",
        help="e2e mode only: FastAPI app base URL for tool HTTP calls.",
    )
    parser.add_argument(
        "--pace-seconds",
        type=float,
        default=0.0,
        help="Sleep between cases to respect Groq free-tier TPM limits.",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    rc = asyncio.run(_run(args.fixtures, args.mode, args.base_url, args.pace_seconds))
    sys.exit(rc)


if __name__ == "__main__":
    main()

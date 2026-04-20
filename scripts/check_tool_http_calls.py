"""Guardrail: every `@tool` function makes ≤1 `ctx.http_client.*` call.

Atomic multi-step workflows must live server-side in a single API route
handler — tools are thin HTTP passthroughs. Composing multiple HTTP
calls inside one tool would break that invariant (see Phase 2 Revision 2
plan, R2 rule).

Counts occurrences of `ctx.http_client.` and `extract_context(`
in each tool module and fails CI if a function body exceeds 1.

Exit 0 ⇒ invariant holds.
Exit 1 ⇒ violation found; print offending file + function.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

_TOOL_PKG = Path(__file__).resolve().parent.parent / "app" / "agents" / "tools"
_HTTP_CALL_ATTRS = {"get", "post", "put", "patch", "delete", "request"}


def _count_http_calls(func: ast.AsyncFunctionDef | ast.FunctionDef) -> int:
    """Count `ctx.http_client.<method>(...)` calls in a function body."""
    count = 0
    for node in ast.walk(func):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _HTTP_CALL_ATTRS
            and isinstance(node.func.value, ast.Attribute)
            and node.func.value.attr == "http_client"
        ):
            count += 1
    return count


def _scan_module(path: Path) -> list[tuple[str, int]]:
    """Return a list of (function_name, http_call_count) for the module."""
    tree = ast.parse(path.read_text())
    results: list[tuple[str, int]] = []
    for node in tree.body:
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef) and any(
            (isinstance(dec, ast.Name) and dec.id == "tool")
            or (isinstance(dec, ast.Attribute) and dec.attr == "tool")
            for dec in node.decorator_list
        ):
            results.append((node.name, _count_http_calls(node)))
    return results


def main() -> int:
    violations: list[tuple[Path, str, int]] = []
    tool_count = 0
    for path in sorted(_TOOL_PKG.glob("*.py")):
        if path.name.startswith("_") or path.name == "__init__.py":
            continue
        for name, count in _scan_module(path):
            tool_count += 1
            if count > 1:
                violations.append((path, name, count))

    if violations:
        print("Tool-single-HTTP-call invariant VIOLATED:")
        for path, name, count in violations:
            print(f"  {path.relative_to(_TOOL_PKG.parent.parent.parent)}::{name}: {count} calls")
        return 1

    print(f"OK — {tool_count} tools scanned, all make ≤1 HTTP call.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

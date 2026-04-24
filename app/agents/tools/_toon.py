"""TOON (Token-Oriented Object Notation) serialization for tool outputs.

### Why

Tool outputs — particularly the product catalog — get dumped back into the
LLM as `ToolMessage` content for the next turn. JSON repeats every field
name on every row and burns tokens on quotes/colons/braces. TOON states
the field list *once* as a header and emits each row as a comma-separated
line, dropping ~50 % of the tokens on a typical uniform array of objects.

### Format (from `toonformat.com`, aligned with the canonical spec)

Tabular array of uniform objects::

    products[N]{id,name,unit,price,in_stock}:
      BAS-001,Basil,bunch,40,true
      SPI-001,Spinach,bunch,45,false

Rules:
- Header line declares array name, count, and ordered field list.
- Rows are two-space-indented, comma-separated, in header-field order.
- Values containing `,`, `\\n`, or `"` are double-quoted; internal `"`
  are escaped by doubling (`""`). This matches RFC 4180 quoting so the
  LLM can parse it mechanically if asked.
- Booleans → `true`/`false`. ``None`` → empty string.

The implementation is deliberately tiny + dependency-free — we avoid
adding a PyPI package just to encode one shape. If TOON usage spreads
beyond the catalog tool we can revisit importing a library.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

_QUOTE_TRIGGERS = {",", "\n", '"'}


def to_toon_table(
    items: Sequence[Mapping[str, Any]],
    *,
    name: str,
    fields: Sequence[str] | None = None,
) -> str:
    """Serialize a uniform array of objects to a TOON table.

    Args:
        items: Sequence of dict-shaped rows. All rows are assumed to share
            the same set of keys; if ``fields`` is omitted, the first
            row's keys define the column order.
        name: Array name for the header line (e.g., ``"products"``).
        fields: Optional explicit column order. When supplied, missing
            keys on any row render as empty cells; extra keys are
            dropped. Lets callers pick a subset.

    Returns:
        The full TOON document as a single string. Always ends with the
        header line plus one line per row (no trailing newline).
    """
    if not items:
        return f"{name}[0]{{}}:" if fields is None else f"{name}[0]{{{','.join(fields)}}}:"

    column_order: list[str] = list(fields) if fields is not None else list(items[0].keys())
    header = f"{name}[{len(items)}]{{{','.join(column_order)}}}:"
    lines = [header]
    for item in items:
        row = [_format_cell(item.get(col)) for col in column_order]
        lines.append("  " + ",".join(row))
    return "\n".join(lines)


def _format_cell(value: Any) -> str:
    """Format a single cell value for TOON. Keeps it RFC 4180-compatible."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    if any(trigger in text for trigger in _QUOTE_TRIGGERS):
        return '"' + text.replace('"', '""') + '"'
    return text

"""Prompt loader — YAML metadata + Jinja templating.

File layout:
  app/agents/prompts/
    __init__.py              (this module — loader + module-level constants)
    supervisor.yaml
    order_agent.yaml
    faq_agent.yaml
    payment_agent.yaml
    _partials/
      voice_base.j2          (shared voice block included by specialists)

Each YAML document has exactly these keys:
  name          — must match the filename stem
  version       — semver string; bump when template content changes
  description   — one-line summary, not used at runtime but surfaces in docs
  template      — the Jinja2 template string; may use `{% include %}` against
                  partial paths rooted at `app/agents/prompts/`

Templates render at module import time — malformed YAML or Jinja syntax
errors fail the import, not a later customer turn. Rendered strings are
exposed as module-level constants (`SUPERVISOR_PROMPT`, etc.) for drop-in
compat with earlier `prompts.py` usage.

`StrictUndefined` is on so any referenced variable that isn't supplied
raises immediately — at present our templates are fully static (no render
kwargs), so a StrictUndefined error means a typo in the template.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

_DIR = Path(__file__).parent

_env: Environment = Environment(
    loader=FileSystemLoader(str(_DIR)),
    autoescape=False,
    keep_trailing_newline=False,
    trim_blocks=True,
    lstrip_blocks=True,
    undefined=StrictUndefined,
)

_REQUIRED_KEYS: frozenset[str] = frozenset({"name", "version", "template"})


def _load_yaml(name: str) -> dict[str, Any]:
    yaml_path = _DIR / f"{name}.yaml"
    if not yaml_path.is_file():
        msg = f"No prompt YAML for name={name!r} at {yaml_path}"
        raise FileNotFoundError(msg)
    loaded = yaml.safe_load(yaml_path.read_text()) or {}
    if not isinstance(loaded, dict):
        msg = f"{yaml_path}: YAML root must be a mapping, got {type(loaded).__name__}"
        raise TypeError(msg)
    missing = _REQUIRED_KEYS - loaded.keys()
    if missing:
        msg = f"{yaml_path}: missing required keys {sorted(missing)!r}"
        raise KeyError(msg)
    if loaded["name"] != name:
        msg = (
            f"{yaml_path}: name mismatch — YAML says {loaded['name']!r}, "
            f"filename suggests {name!r}"
        )
        raise ValueError(msg)
    return loaded


@lru_cache(maxsize=16)
def get(name: str) -> str:
    """Load + render the prompt identified by `name`.

    Returns the rendered template string with trailing whitespace stripped.
    """
    data = _load_yaml(name)
    template_str: str = str(data["template"])
    rendered = _env.from_string(template_str).render()
    return rendered.strip()


def metadata(name: str) -> dict[str, Any]:
    """Return the non-template metadata (name, version, description, ...)."""
    data = _load_yaml(name)
    return {k: v for k, v in data.items() if k != "template"}


# Rendered constants — fail at import time if any prompt is malformed.
SUPERVISOR_PROMPT: str = get("supervisor")
ORDER_AGENT_PROMPT: str = get("order_agent")
FAQ_AGENT_PROMPT: str = get("faq_agent")
PAYMENT_AGENT_PROMPT: str = get("payment_agent")

__all__ = [
    "FAQ_AGENT_PROMPT",
    "ORDER_AGENT_PROMPT",
    "PAYMENT_AGENT_PROMPT",
    "SUPERVISOR_PROMPT",
    "get",
    "metadata",
]

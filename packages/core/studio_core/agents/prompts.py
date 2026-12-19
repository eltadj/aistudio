"""Agents' prompts: Jinja2 templates under `settings.prompts_dir` (docs/plan.md, section 14).

`<agent>.md` is an agent's system prompt; `<group>/<action>.md` the user turn of one action.
A variable a template uses must be given (StrictUndefined): a missing one is a ConfigError,
never a silently empty prompt.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import jinja2

from studio_core.errors import ConfigError


class PromptLibrary:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.env = jinja2.Environment(
            loader=jinja2.FileSystemLoader(root),
            undefined=jinja2.StrictUndefined,
            autoescape=False,  # prompts are text, not HTML
            keep_trailing_newline=False,
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def render(self, template: str, /, **context: Any) -> str:
        try:
            return self.env.get_template(template).render(**context).strip()
        except jinja2.TemplateNotFound as exc:
            raise ConfigError(
                f"prompt {template} is missing under {self.root}", prompt=template
            ) from exc
        except jinja2.UndefinedError as exc:
            raise ConfigError(f"prompt {template}: {exc.message}", prompt=template) from exc

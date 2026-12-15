"""Typed refusal for every recipe stage. A code names the reason; no detail carries a value."""

from __future__ import annotations


class RecipeError(ValueError):
    """A recipe, plan, selection, verification or proposal was refused.

    ``code`` is stable and machine-readable. ``detail`` names fields or counts only; it never
    carries an observed value, typed text or a secret.
    """

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


def require(condition: bool, code: str, detail: str = "") -> None:
    if not condition:
        raise RecipeError(code, detail)

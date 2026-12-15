"""Data-only app recipes above the interaction core (docs/recipes.md).

A recipe plans already-supported ``footwork do`` operations against IDs resolved from the current
observation, binds that plan to the session scope, the observation generation and the recipe's
content hash, and verifies a declared postcondition from a later observation. It grants no authority
and dispatches nothing.
"""

from .cli import add_parser, cmd_recipe
from .errors import RecipeError
from .schema import Recipe, load_recipe_json, validate_recipe

__all__ = ["Recipe", "RecipeError", "add_parser", "cmd_recipe", "load_recipe_json", "validate_recipe"]

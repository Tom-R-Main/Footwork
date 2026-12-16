"""Layer 1 — Execution guard, authorization boundaries, grants, and secret redaction."""

from __future__ import annotations

from jevdual.arbiter import ArbiterPolicy, destructive_match
from jevdual.authorize import JUDGED_ROUTES, Authorizer, NativeAction, Route, action_for
from jevdual.browser_guard import GuardRefused, authorize
from jevdual.grants import Grant, Proposal, consume, issue, load, record, why_not
from jevdual.policy import JevExtraMissingError, require_typesafe_sdk
from jevdual.secrets import Redactor, SecretError, SecretLeak, SecretStore, origin_allows

authorize_browser = authorize

__all__ = [
    "JUDGED_ROUTES",
    "ArbiterPolicy",
    "Authorizer",
    "Grant",
    "GuardRefused",
    "JevExtraMissingError",
    "NativeAction",
    "Proposal",
    "Redactor",
    "Route",
    "SecretError",
    "SecretLeak",
    "SecretStore",
    "action_for",
    "authorize",
    "authorize_browser",
    "consume",
    "destructive_match",
    "issue",
    "load",
    "origin_allows",
    "record",
    "require_typesafe_sdk",
    "why_not",
]

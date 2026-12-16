"""Layer 1 — Execution guard, authorization boundaries, grants, and secret redaction."""

from __future__ import annotations

from jevdual.arbiter import ArbiterPolicy, destructive_match
from jevdual.authorize import JUDGED_ROUTES, Authorizer, NativeAction, Route, action_for
from jevdual.browser_guard import GuardRefused, authorize
from jevdual.grants import Grant, Proposal, consume, issue, load, record, why_not
from jevdual.policy import JevExtraMissingError, require_typesafe_sdk
from jevdual.secrets import Redactor, SecretError, SecretLeak, SecretStore, origin_allows
from jevdual.target_exclusion import (
    DEMOGEEK_BUNDLE_ID,
    ExcludedTargetPolicyError,
    ExcludedTargetRefusal,
    ExclusionPolicy,
    TargetIdentity,
    active_exclusion_policy,
    detect_host_exclusions,
)
from jevdual.target_exclusion import (
    REFUSAL_CODE as EXCLUDED_TARGET_CODE,
)

authorize_browser = authorize

__all__ = [
    "DEMOGEEK_BUNDLE_ID",
    "EXCLUDED_TARGET_CODE",
    "JUDGED_ROUTES",
    "ArbiterPolicy",
    "Authorizer",
    "ExcludedTargetPolicyError",
    "ExcludedTargetRefusal",
    "ExclusionPolicy",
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
    "TargetIdentity",
    "action_for",
    "active_exclusion_policy",
    "authorize",
    "authorize_browser",
    "consume",
    "destructive_match",
    "detect_host_exclusions",
    "issue",
    "load",
    "origin_allows",
    "record",
    "require_typesafe_sdk",
    "why_not",
]

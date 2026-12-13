"""Resolve the review choice before source retrieval, command hashing or registration."""
from __future__ import annotations

from typing import Any, Protocol

from src.console_error import ConsoleError
from src.review.beslisboom_path_v1 import review_path_for_klasse
from src.review.review_configuration_v1 import (
    CONTRACT, CONTRACT_V2, eligible_reviewers, from_review_policy, legacy_default,
    policy_for_configuration, validate_configuration,
)
from src.review.review_policy_rules_v1 import participants, required_reviewers


class ReviewAccounts(Protocol):
    def list_accounts(self) -> list[dict[str, Any]]: ...

    def _resolve_named_reviewers(self, named_reviewers: list[str], uploader_id: str) -> list[str]: ...

    def _validated_review_policy(self, value: dict[str, Any]) -> dict[str, Any]: ...


def _validate(configuration, uploader_id):
    try:
        return validate_configuration(configuration, uploader_id=uploader_id)
    except ValueError as exc:
        raise ConsoleError(str(exc)) from None


def _chosen_configuration(accounts, choice, uploader_id):
    if choice is None:
        return None
    keys = {"option", "four_eyes_required", "reviewers", "readers"}
    if (not isinstance(choice, dict) or set(choice) - {"contract"} != keys
            or choice.get("contract", CONTRACT) not in {CONTRACT, CONTRACT_V2}):
        raise ConsoleError("invalid_review_configuration")
    value = _validate({
        "contract": CONTRACT, **choice, "revision": 1, "locked_at": None, "source": "chosen",
    }, uploader_id)
    account_ids = {account["account_id"] for account in accounts.list_accounts()}
    if any(reader not in account_ids for reader in value["readers"]):
        raise ConsoleError("unknown_reader")
    return value


def _without_policy(accounts, configuration, named, uploader_id):
    if configuration is not None and not named:
        named = list(configuration["reviewers"])
    if configuration is not None and configuration["option"] == "uploader_sole" and not named:
        reviewers = [uploader_id]
    else:
        reviewers = accounts._resolve_named_reviewers(named, uploader_id)
    if configuration is not None:
        if set(reviewers) - {uploader_id} != set(configuration["reviewers"]):
            raise ConsoleError("review_configuration_policy_conflict")
        if configuration["contract"] == CONTRACT_V2:
            if set(reviewers) != eligible_reviewers(configuration, uploader_id=uploader_id):
                raise ConsoleError("review_configuration_policy_conflict")
    return reviewers


def _check_policy_choice(configuration, policy, reviewers, uploader_id):
    if required_reviewers(policy) - {uploader_id} != set(configuration["reviewers"]):
        raise ConsoleError("review_configuration_policy_conflict")
    if configuration["contract"] == CONTRACT:
        mapped = from_review_policy(policy, uploader_id=uploader_id)
        # In v1 both colleagues are required regardless of the four-eyes flag.
        if (not mapped["needs_choice"]
                and mapped["four_eyes_required"] != configuration["four_eyes_required"]
                and not mapped["option"] == configuration["option"] == "two_others"):
            raise ConsoleError("review_configuration_policy_conflict")
    if set(configuration["readers"]) & set(reviewers):
        raise ConsoleError("review_configuration_reader_is_reviewer")


def resolve_ingest_review(
    accounts: ReviewAccounts, *, actor_id: str, class_: str, named_reviewers: list[str],
    review_choice: dict[str, Any] | None, review_policy: dict[str, Any] | None,
) -> tuple[list[str], dict[str, Any] | None, dict[str, Any] | None]:
    """Return ordered reviewers, policy and configuration for the same upload."""
    configuration = _chosen_configuration(accounts, review_choice, actor_id)
    policy_from_choice = False
    if configuration is not None:
        derived = policy_for_configuration(configuration, uploader_id=actor_id)
        # v2 fixes the policy. v1 retains an explicit policy subject to membership checks.
        if configuration["contract"] == CONTRACT_V2 or (derived is not None and review_policy is None):
            if review_policy is not None and review_policy != derived:
                raise ConsoleError("review_configuration_policy_conflict")
            policy_from_choice = review_policy is None and derived is not None
            review_policy = derived
            if review_policy is None:
                if configuration["option"] == "uploader_and_other" and not named_reviewers:
                    named_reviewers = [*configuration["reviewers"], actor_id]
                if review_path_for_klasse(class_) == "boom":
                    raise ConsoleError("decision_tree_needs_all_reviewers_required")

    if review_policy is None:
        reviewers = _without_policy(accounts, configuration, named_reviewers, actor_id)
        if configuration is None:
            default = legacy_default({"uploader_account_id": actor_id, "named_reviewers": reviewers})
            default.pop("needs_choice")
            configuration = _validate(default, actor_id)
        return reviewers, None, configuration

    policy = accounts._validated_review_policy(review_policy)
    reviewers = participants(policy)
    named, members = set(named_reviewers or ()), set(reviewers)
    if policy_from_choice and named_reviewers:
        # The derived policy can add the uploader to the supplied names (#1072).
        named = set(accounts._resolve_named_reviewers(named_reviewers, actor_id)) - {actor_id}
        members -= {actor_id}
    if named_reviewers and named != members:
        raise ConsoleError("review_policy_membership_conflict")
    if configuration is not None:
        _check_policy_choice(configuration, policy, reviewers, actor_id)
    return reviewers, policy, configuration

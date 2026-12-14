"""Pure public closure checks for Goppi's evalset authoring exchange."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping
from typing import Any, NoReturn, cast

from eosa_core.canonical import CanonicalizationError

from eosa.instrument.evidence.goppi_identity import goppi_canonical_bytes, length_prefixed_digest

RESULT_SCHEMA = "goppi_authoring_review.v1"
SOURCE_SCHEMA = "goppi.evalset_authoring_exchange.v1"
MEMBERS = (
    "manifest.json",
    "draft-binding.json",
    "authoring-view.json",
    "evalset-approval.json",
    "generation.json",
)
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
_CHECKLIST_JSON = (
    '{"no_solution_diffs":true,"no_hidden_verifier_in_authoring":true,'
    '"split_fixed_before_candidate_results":true,"private_confirm_separated":true}'
)
MIN_CASES = 2


class AuthoringInputError(ValueError):
    """Finite error without source-controlled text."""

    def __init__(self, code: str, reason: str, location: str = "/exchange") -> None:
        self.code, self.reason, self.location = code, reason, location
        super().__init__(reason)


def _fail(reason: str, location: str, *, binding: bool = False) -> NoReturn:
    raise AuthoringInputError(
        "INPUT_BINDING_MISMATCH" if binding else "INVALID_INPUT", reason, location
    )


def _closed(value: object, fields: str, location: str, optional: str = "") -> dict[str, Any]:
    if type(value) is not dict:
        _fail("AUTHORING_SHAPE_INVALID", location)
    result = cast(dict[str, Any], value)
    required = set(fields.split())
    if not required <= set(result) or set(result) - required - set(optional.split()):
        _fail("AUTHORING_SHAPE_INVALID", location)
    return result


def _digest(value: object, location: str) -> str:
    if type(value) is not str or _DIGEST.fullmatch(value) is None:
        _fail("AUTHORING_SHAPE_INVALID", location)
    return value


def _text(value: object, location: str) -> str:
    if type(value) is not str or not value:
        _fail("AUTHORING_SHAPE_INVALID", location)
    return value


def _tag(document: dict[str, Any], domain: str, location: str) -> None:
    payload = {key: value for key, value in document.items() if key != "content_digest"}
    try:
        expected = length_prefixed_digest((domain, goppi_canonical_bytes(payload).decode("utf-8")))
    except CanonicalizationError:
        _fail("AUTHORING_SHAPE_INVALID", location)
    if _digest(document["content_digest"], location) != expected:
        _fail("AUTHORING_DIGEST_MISMATCH", location, binding=True)


def _canonical(name: str, document: dict[str, Any], raw: bytes) -> None:
    try:
        expected = goppi_canonical_bytes(document) + b"\n"
    except CanonicalizationError:
        _fail("AUTHORING_SHAPE_INVALID", "/exchange/" + name)
    if raw != expected:
        _fail("AUTHORING_CANONICAL_BYTES_MISMATCH", "/exchange/" + name, binding=True)


def _view_case(value: object, location: str) -> str:
    case = _closed(
        value,
        "case_id family instruction verifier budget source content_digest",
        location,
        "candidate_call_digest",
    )
    _text(case["family"], location)
    _text(case["instruction"], location)
    _digest(case["content_digest"], location)
    if "candidate_call_digest" in case:
        _digest(case["candidate_call_digest"], location)
    verifier = _closed(
        case["verifier"], "verifier_id verifier_digest outcome deterministic", location
    )
    _text(verifier["verifier_id"], location)
    _digest(verifier["verifier_digest"], location)
    if verifier["outcome"] not in ("binary", "scalar") or verifier["deterministic"] is not True:
        _fail("AUTHORING_SHAPE_INVALID", location)
    budget = _closed(case["budget"], "max_steps max_tokens max_cost_usd timeout_ms", location)
    for field in ("max_steps", "max_tokens", "timeout_ms"):
        if type(budget[field]) is not int or budget[field] <= 0:
            _fail("AUTHORING_SHAPE_INVALID", location)
    cost: object = budget["max_cost_usd"]
    if type(cost) not in (int, float):
        _fail("AUTHORING_SHAPE_INVALID", location)
    number = cast(int | float, cost)
    try:
        valid_cost = math.isfinite(number) and number >= 0
    except OverflowError:
        valid_cost = False
    if not valid_cost:
        _fail("AUTHORING_SHAPE_INVALID", location)
    source = _closed(case["source"], "kind reference content_digest", location)
    if source["kind"] not in ("git_pr", "manual", "synthetic"):
        _fail("AUTHORING_SHAPE_INVALID", location)
    _text(source["reference"], location)
    _digest(source["content_digest"], location)
    return _text(case["case_id"], location)


def _public_draft(
    draft: dict[str, Any], view: dict[str, Any], view_raw: bytes
) -> tuple[list[str], list[str]]:
    location = "/exchange/draft-binding.json"
    _closed(
        draft,
        "schema draft_digest evalset_digest evalset_id classification split_policy_digest "
        "assignment_digest split_salt_origin case_ids authoring_view_sha256 content_digest",
        location,
    )
    if draft["schema"] != "goppi.evalset_authoring_public_draft.v1":
        _fail("AUTHORING_UNSUPPORTED_FORMAT", location)
    if draft["classification"] not in ("synthetic_fixture", "curated_development") or draft[
        "split_salt_origin"
    ] not in ("unmarked", "csprng_generated"):
        _fail("AUTHORING_SHAPE_INVALID", location)
    _text(draft["evalset_id"], location)
    for name in ("draft_digest", "evalset_digest", "split_policy_digest", "assignment_digest"):
        _digest(draft[name], location)
    _tag(draft, "goppi:evalset-authoring-public-draft:v1", location)
    ids_value: object = draft["case_ids"]
    if type(ids_value) is not list or len(cast(list[object], ids_value)) < MIN_CASES:
        _fail("AUTHORING_SHAPE_INVALID", location)
    ids = cast(list[object], ids_value)
    if any(type(item) is not str or not item for item in ids) or len(
        set(cast(list[str], ids))
    ) != len(ids):
        _fail("AUTHORING_SHAPE_INVALID", location)
    if _digest(draft["authoring_view_sha256"], location) != (
        "sha256:" + hashlib.sha256(view_raw).hexdigest()
    ):
        _fail("AUTHORING_VIEW_BINDING_MISMATCH", location, binding=True)
    view_location = "/exchange/authoring-view.json"
    _closed(
        view, "schema evalset_digest split_policy_digest assignment_digest cases", view_location
    )
    if view["schema"] != "goppi.authoring_view.v1" or any(
        view[field] != draft[field]
        for field in ("evalset_digest", "split_policy_digest", "assignment_digest")
    ):
        _fail("AUTHORING_VIEW_BINDING_MISMATCH", view_location, binding=True)
    cases_value: object = view["cases"]
    if type(cases_value) is not list or not cast(list[object], cases_value):
        _fail("AUTHORING_SHAPE_INVALID", view_location)
    public_ids = [
        _view_case(item, f"{view_location}/cases/{index}")
        for index, item in enumerate(cast(list[object], cases_value))
    ]
    if len(set(public_ids)) != len(public_ids) or not set(public_ids) < set(cast(list[str], ids)):
        _fail("AUTHORING_VIEW_BINDING_MISMATCH", view_location, binding=True)
    return cast(list[str], ids), public_ids


def _approval(receipt: dict[str, Any], draft: dict[str, Any], ids: list[str]) -> None:
    location = "/exchange/evalset-approval.json"
    _closed(
        receipt,
        "schema draft_digest evalset_digest decision reviewer_id leakage_checklist "
        "case_ids decided_at assignment_digest content_digest",
        location,
        "split_salt_origin",
    )
    if (
        receipt["schema"] != "goppi.evalset_approval_receipt.v1"
        or receipt["decision"] != "approved"
    ):
        _fail("AUTHORING_SHAPE_INVALID", location)
    checklist = _closed(
        receipt["leakage_checklist"],
        "no_solution_diffs no_hidden_verifier_in_authoring "
        "split_fixed_before_candidate_results private_confirm_separated",
        location,
    )
    if any(value is not True for value in checklist.values()):
        _fail("AUTHORING_SHAPE_INVALID", location)
    receipt_ids: object = receipt["case_ids"]
    if type(receipt_ids) is not list or any(
        type(item) is not str for item in cast(list[object], receipt_ids)
    ):
        _fail("AUTHORING_SHAPE_INVALID", location)
    if (
        set(cast(list[str], receipt_ids)) != set(ids)
        or len(cast(list[str], receipt_ids)) != len(ids)
        or any(
            receipt[name] != draft[name]
            for name in ("draft_digest", "evalset_digest", "assignment_digest")
        )
        or receipt.get("split_salt_origin", "unmarked") != draft["split_salt_origin"]
    ):
        _fail("AUTHORING_APPROVAL_BINDING_MISMATCH", location, binding=True)
    _text(receipt["reviewer_id"], location)
    _text(receipt["decided_at"], location)
    parts = [
        receipt["schema"],
        receipt["draft_digest"],
        receipt["evalset_digest"],
        receipt["decision"],
        receipt["reviewer_id"],
        _CHECKLIST_JSON,
        *cast(list[str], receipt_ids),
        receipt["decided_at"],
        receipt["assignment_digest"],
    ]
    if "split_salt_origin" in receipt:
        parts.extend(("split-salt-origin", cast(str, receipt["split_salt_origin"])))
    if _digest(receipt["content_digest"], location) != length_prefixed_digest(
        ("goppi:evalset-approval-receipt-digest:v1", *parts)
    ):
        _fail("AUTHORING_DIGEST_MISMATCH", location, binding=True)


def _manifest(
    manifest: dict[str, Any],
    documents: Mapping[str, dict[str, Any]],
    identities: Mapping[str, tuple[str, int]],
) -> None:
    location = "/exchange/manifest.json"
    _closed(
        manifest,
        "schema state draft_digest evalset_digest approval_receipt_digest "
        "generation_digest members content_digest",
        location,
    )
    if manifest["schema"] != SOURCE_SCHEMA or manifest["state"] not in (
        "draft_pending_review",
        "evalset_approved",
    ):
        _fail("AUTHORING_UNSUPPORTED_FORMAT", location)
    names = set(documents) - {"manifest.json"}
    if ("evalset-approval.json" in names) != (manifest["state"] == "evalset_approved"):
        _fail("AUTHORING_APPROVAL_STATE_MISMATCH", location, binding=True)
    if ("generation.json" in names) != (manifest["generation_digest"] is not None):
        _fail("AUTHORING_GENERATION_STATE_MISMATCH", location, binding=True)
    members: object = manifest["members"]
    if type(members) is not dict or set(cast(dict[str, object], members)) != names:
        _fail("AUTHORING_MEMBERS_MISMATCH", location, binding=True)
    for name in names:
        member = _closed(cast(dict[str, object], members)[name], "sha256 byte_length", location)
        if member["sha256"] != identities[name][0] or member["byte_length"] != identities[name][1]:
            _fail("AUTHORING_MEMBERS_MISMATCH", location, binding=True)
    _tag(manifest, "goppi:evalset-authoring-exchange:v1", location)


def review_authoring_exchange(
    documents: Mapping[str, dict[str, Any]],
    raw: Mapping[str, bytes],
    identities: Mapping[str, tuple[str, int]],
) -> dict[str, object]:
    """Check the public projection while leaving private draft claims unverified."""
    manifest = documents["manifest.json"]
    _manifest(manifest, documents, identities)
    draft = documents["draft-binding.json"]
    view = documents["authoring-view.json"]
    for name in ("draft-binding.json", "authoring-view.json"):
        _canonical(name, documents[name], raw[name])
    ids, public_ids = _public_draft(draft, view, raw["authoring-view.json"])
    if any(manifest[name] != draft[name] for name in ("draft_digest", "evalset_digest")):
        _fail("AUTHORING_BINDING_MISMATCH", "/exchange/manifest.json", binding=True)
    approval: dict[str, Any] | None = None
    if manifest["state"] == "evalset_approved":
        approval = documents["evalset-approval.json"]
        _canonical("evalset-approval.json", approval, raw["evalset-approval.json"])
        _approval(approval, draft, ids)
        if manifest["approval_receipt_digest"] != approval["content_digest"]:
            _fail("AUTHORING_BINDING_MISMATCH", "/exchange/manifest.json", binding=True)
    elif manifest["approval_receipt_digest"] is not None:
        _fail("AUTHORING_APPROVAL_STATE_MISMATCH", "/exchange/manifest.json", binding=True)
    generation: dict[str, Any] | None = None
    if "generation.json" in documents:
        generation = _closed(
            documents["generation.json"],
            "schema draft_digest generation_digest spec_digest response_sha256 "
            "tool model content_digest",
            "/exchange/generation.json",
        )
        _canonical("generation.json", generation, raw["generation.json"])
        if generation["schema"] != "goppi.evalset_generation_export.v1":
            _fail("AUTHORING_UNSUPPORTED_FORMAT", "/exchange/generation.json")
        for field in ("generation_digest", "spec_digest", "response_sha256"):
            _digest(generation[field], "/exchange/generation.json")
        _text(generation["tool"], "/exchange/generation.json")
        _text(generation["model"], "/exchange/generation.json")
        _tag(generation, "goppi:evalset-generation-export:v1", "/exchange/generation.json")
        if (
            generation["draft_digest"] != draft["draft_digest"]
            or manifest["generation_digest"] != generation["generation_digest"]
        ):
            _fail(
                "AUTHORING_GENERATION_BINDING_MISMATCH", "/exchange/generation.json", binding=True
            )
    return {
        "schema": RESULT_SCHEMA,
        "state": manifest["state"],
        "source_format": SOURCE_SCHEMA,
        "input_members": [
            {"path": name, "sha256": identities[name][0], "bytes": identities[name][1]}
            for name in sorted(identities)
        ],
        "public_draft": draft,
        "public_case_count": len(public_ids),
        "approval": approval,
        "generation": generation,
        "manifest_digest": manifest["content_digest"],
        "trust_scope": {
            "verifier_report_state": "not_performed",
            "verifier_source": None,
            "verifier_identity_verified": False,
            "integrity_scope": "self_consistent_content_closure",
            "authenticity": "content_digest_only",
            "private_draft_digest_independently_recomputed": False,
            "reviewer_identity_independently_verified": False,
            "generation_origin_independently_verified": False,
            "profile_criteria_sealed": False,
            "independent_provenance_established": False,
        },
        "next_actions": [
            "verify_task_quality_and_profile_criteria"
            if approval is not None
            else "obtain_human_evalset_review"
        ],
    }

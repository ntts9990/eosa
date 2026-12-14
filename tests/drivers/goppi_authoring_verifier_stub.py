"""Non-verifying protocol stub for installed eosa authoring wiring."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ARGC = 6


def main() -> int:
    if (
        len(sys.argv) != ARGC
        or sys.argv[1:4] != ["evalset", "verify-authoring-exchange", "--input"]
        or sys.argv[5] != "--json"
    ):
        return 2
    manifest = json.loads((Path(sys.argv[4]) / "manifest.json").read_bytes())
    data = {
        "schema": "goppi.evalset_authoring_exchange_verify_result.v1",
        "action": "evalset_verify_authoring_exchange",
        "state": manifest["state"],
        "draft_digest": manifest["draft_digest"],
        "approval_receipt_digest": manifest["approval_receipt_digest"],
        "generation_digest": manifest["generation_digest"],
        "manifest_digest": manifest["content_digest"],
        "integrity_scope": "self_consistent_content_closure",
        "authenticity": "content_digest_only",
        "private_draft_digest_independently_recomputed": False,
        "profile_criteria_sealed": False,
        "independent_provenance_established": False,
        "next_command": None,
    }
    print(
        json.dumps(
            {
                "schema": "goppi.command_result.v1",
                "command": "evalset",
                "status": "success",
                "code": "COMMAND_COMPLETED",
                "exit_code": 0,
                "data": data,
                "human_review": "required",
                "merge_authorized": False,
                "revert_authorized": False,
                "content_digest": "sha256:" + "0" * 64,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

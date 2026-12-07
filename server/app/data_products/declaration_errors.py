"""Stable, sanitized declaration issues shared by parsing and catalog validation."""

import re
from collections.abc import Iterable

from fastapi import HTTPException
from pydantic import BaseModel


class DeclarationIssue(BaseModel):
    code: str
    path: str
    message: str


_PUBLIC_RECOVERY = {
    "DOMAIN_CONTRIBUTION_DISABLED": (
        403,
        "Delivery & consumption contributions are disabled for the accountable Data Domain. Ask an administrator to review its feature scope.",
        "/domain",
    ),
    "DOMAIN_SCOPE_UNAVAILABLE": (
        403,
        "The accountable Data Domain is unavailable.",
        "/domain",
    ),
    "STANDARD_VERSION": (
        422,
        "Use ODPS apiVersion v1.1.0.",
        "/apiVersion",
    ),
    "DECLARATION_PARSE": (
        422,
        "Supply a JSON/YAML object with unique string keys, JSON-compatible values and no YAML aliases or custom tags.",
        None,
    ),
    "DECLARATION_SIZE": (422, "Limit the declaration to 256 KiB.", "/"),
    "DECLARATION_COMPLEXITY": (
        422,
        "Limit the declaration to 64 levels and 10,000 nodes.",
        None,
    ),
    "ODPS_SCHEMA": (
        422,
        "Correct this field against the pinned ODPS 1.1.0 schema.",
        None,
    ),
    "PUBLICATION_PROFILE": (
        422,
        "Correct this field against Marketplace profile marketplace-publishing-v1; use exactly one existing human owner reference.",
        None,
    ),
    "PUBLICATION_REVISION_CONFLICT": (
        409,
        "The publication plan changed; validate again and use the new expected_revision before publishing.",
        "/expected_revision",
    ),
}
_PUBLIC_ROOT_PATHS = frozenset(
    {
        "/",
        "/apiVersion",
        "/kind",
        "/id",
        "/name",
        "/version",
        "/domain",
        "/type",
        "/status",
        "/description",
        "/description/purpose",
        "/team",
        "/team/members",
        "/customProperties",
        "/inputPorts",
        "/outputPorts",
    }
)
_INDEX = r"(?:0|[1-9][0-9]{0,3})"
_PROFILE_FIELD = (
    r"(?:profile|domain_id|environment|owner_reference_kind|"
    r"owner_email_reference_kind|update_frequency|predecessor_id)"
)
_PUBLIC_PATH_PATTERNS = (
    rf"/team/members/{_INDEX}(?:/(?:username|role))?",
    rf"/customProperties/{_INDEX}(?:/(?:property|vendor|value(?:/{_PROFILE_FIELD})?))?",
    rf"/(?:inputPorts|outputPorts)/{_INDEX}(?:/name|/customProperties"
    rf"(?:/{_INDEX}(?:/(?:property|vendor|value(?:/profile|/elements"
    rf"(?:/{_INDEX}(?:/(?:logical_name|kind|qualified_name|parent|description|schema))?)?)?))?)?)?",
)


def public_declaration_issues(error: HTTPException) -> list[DeclarationIssue]:
    # Consumers receive only approved diagnostic meaning, never exception text, values or invented field names.
    detail: object = error.detail
    if not isinstance(detail, dict):
        return []
    code = detail.get("code")
    if not isinstance(code, str) or code not in _PUBLIC_RECOVERY:
        return []
    status, message, fixed_path = _PUBLIC_RECOVERY[code]
    if error.status_code != status:
        return []
    if fixed_path is not None:
        return [DeclarationIssue(code=code, path=fixed_path, message=message)]
    raw_issues = detail.get("issues")
    paths: dict[str, None] = {}
    for issue in raw_issues[:20] if isinstance(raw_issues, list) else []:
        if not isinstance(issue, dict) or issue.get("code") != code:
            continue
        path = issue.get("path")
        # Unknown locations collapse to the declaration root instead of reflecting untrusted keys.
        if (
            not isinstance(path, str)
            or len(path) > 512
            or not (
                path in _PUBLIC_ROOT_PATHS
                or any(re.fullmatch(pattern, path) for pattern in _PUBLIC_PATH_PATTERNS)
            )
        ):
            path = "/"
        paths[path] = None
    return [
        DeclarationIssue(code=code, path=path, message=message)
        for path in (paths or {"/": None})
    ]


def pointer(parts: Iterable[str | int]) -> str:
    return "/" + "/".join(
        str(part).replace("~", "~0").replace("/", "~1") for part in parts
    )


def declaration_error(
    message: str,
    code: str,
    path: str = "/",
    *,
    status: int = 422,
    issues: list[DeclarationIssue] | None = None,
) -> HTTPException:
    return HTTPException(
        status,
        {
            "code": code,
            "message": message,
            "issues": [
                issue.model_dump()
                for issue in (
                    issues or [DeclarationIssue(code=code, path=path, message=message)]
                )
            ],
        },
    )

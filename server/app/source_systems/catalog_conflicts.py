"""Bounded future-name overlap checks for catalog assignments, separate from runtime precedence."""

from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from fastapi import HTTPException

from app.source_systems.scan_evaluator import (
    EvaluationPolicy,
    evaluate,
    matches,
)
from app.source_systems.scan_schemas import (
    CatalogConflict,
    CatalogConflictRule,
    ContainerInput,
    DomainRuleInput,
    PolicyInput,
    RuleTarget,
    ScopeRuleInput,
)

MatchType = Literal["exact", "glob", "regex"]


@dataclass(frozen=True)
class Overlap:
    # None means bounded analysis could not establish disjointness, never a successful empty result.
    overlaps: bool | None
    witness: str | None = None


def _tokens(match: MatchType, pattern: str) -> tuple[tuple[str, str], ...] | None:
    # Literal, star and single-character tokens cover exact and the common full-name glob language.
    if match == "exact":
        return tuple(("literal", c) for c in pattern)
    if match == "glob":
        if "[" in pattern:
            return None
        return tuple(
            ("star", "") if c == "*" else ("any", "") if c == "?" else ("literal", c)
            for c in pattern
        )
    # Analyze literal regexes and dot/dot-star forms. Other valid regexes remain conservatively uncertain.
    result: list[tuple[str, str]] = []
    index = 1 if pattern.startswith("^") else 0
    while index < len(pattern):
        char = pattern[index]
        if char == "$" and index == len(pattern) - 1:
            break
        if char == "\\":
            index += 1
            if index >= len(pattern) or pattern[index].isalnum():
                return None
            result.append(("literal", pattern[index]))
        elif char == ".":
            if index + 1 < len(pattern) and pattern[index + 1] == "*":
                result.append(("star", ""))
                index += 1
            else:
                result.append(("any", ""))
        elif char in "[](){}*+?|^$":
            return None
        else:
            result.append(("literal", char))
        index += 1
    return tuple(result)


@lru_cache(maxsize=2048)
def overlap(
    left_match: MatchType, left: str, right_match: MatchType, right: str
) -> Overlap:
    # An exact name can be tested safely against every accepted match type, including safe regexes.
    if left_match == "exact" or right_match == "exact":
        exact, match, pattern = (
            (left, right_match, right)
            if left_match == "exact"
            else (right, left_match, left)
        )
        # Catalog names outside the scanner's length contract cannot be a future match.
        if not 1 <= len(exact) <= 255:
            return Overlap(False)
        rule = RuleTarget(name="Overlap", kind="catalog", match=match, pattern=pattern)
        yes = matches(
            rule,
            ContainerInput(kind="catalog", name=exact, canonical_identity="overlap"),
        )
        return Overlap(yes, exact if yes else None)
    a, b = _tokens(left_match, left), _tokens(right_match, right)
    if a is None or b is None:
        return Overlap(None)
    queue = deque([(0, 0, "")])
    seen: dict[tuple[int, int, bool], int] = {}
    # A zero/one-cost traversal finds the shortest shared name without expanding wildcard strings.
    while queue:
        i, j, word = queue.popleft()
        state = (i, j, bool(word))
        if state in seen and seen[state] <= len(word):
            continue
        seen[state] = len(word)
        if len(seen) > 4096:
            return Overlap(None)
        if i == len(a) and j == len(b):
            if word:
                # Dot in regex excludes newlines; validate every witness against the actual matcher.
                rules = [
                    RuleTarget(
                        name="Overlap", kind="catalog", match=left_match, pattern=left
                    ),
                    RuleTarget(
                        name="Overlap", kind="catalog", match=right_match, pattern=right
                    ),
                ]
                node = ContainerInput(
                    kind="catalog", name=word, canonical_identity="overlap"
                )
                return (
                    Overlap(True, word)
                    if all(matches(r, node) for r in rules)
                    else Overlap(None)
                )
            continue
        if i < len(a) and a[i][0] == "star":
            queue.appendleft((i + 1, j, word))
        if j < len(b) and b[j][0] == "star":
            queue.appendleft((i, j + 1, word))
        if i == len(a) or j == len(b) or len(word) >= 255:
            continue
        x, y = a[i], b[j]
        if x[0] == y[0] == "literal" and x[1] != y[1]:
            continue
        char = x[1] if x[0] == "literal" else y[1] if y[0] == "literal" else "a"
        queue.append(
            (
                i if x[0] == "star" else i + 1,
                j if y[0] == "star" else j + 1,
                word + char,
            )
        )
    return Overlap(False)


def _ref(rule: DomainRuleInput | ScopeRuleInput) -> CatalogConflictRule:
    # Explanations expose assignment targets without fetching private mapping-group configuration.
    return CatalogConflictRule(
        name=rule.name,
        expression=rule.pattern,
        match=rule.match,
        domain_kind=rule.action,
        domain_id=rule.domain_id if isinstance(rule, DomainRuleInput) else None,
    )


def _shadowed(
    settings: PolicyInput, left: DomainRuleInput, right: DomainRuleInput
) -> bool:
    # A platform exclusion covering either complete language makes the entire overlap ineligible.
    exclusions = [
        r
        for r in settings.scope_rules
        if r.enabled
        and r.kind == "catalog"
        and r.parent_identity is None
        and r.action == "exclude"
    ]
    for rule in exclusions:
        if rule.match == "glob" and rule.pattern == "*":
            return True
        for target in (left, right):
            if (rule.match, rule.pattern) == (target.match, target.pattern):
                return True
            if target.match == "exact" and matches(
                rule,
                ContainerInput(
                    kind="catalog", name=target.pattern, canonical_identity="overlap"
                ),
            ):
                return True
    return False


def _execution_conflict(settings: PolicyInput, name: str) -> bool:
    # Explanatory witnesses must still conflict after the whole policy's permitted overrides and exclusions.
    return evaluate(
        EvaluationPolicy(settings),
        [ContainerInput(kind="catalog", name=name, canonical_identity="overlap")],
        None,
    ).conflict


def _scope_conflicts(
    settings: PolicyInput, catalog_names: tuple[str, ...]
) -> list[CatalogConflict]:
    # Catalog review has no precedence: distinct rules must remain disjoint, including future exclusions.
    rules = [
        rule
        for rule in settings.scope_rules
        if rule.enabled and rule.kind == "catalog" and rule.parent_identity is None
    ]
    result: list[CatalogConflict] = []
    checked = 0
    for index, left in enumerate(rules):
        for right in rules[index + 1 :]:
            if left.logical_key and left.logical_key == right.logical_key:
                continue
            checked += 1
            if checked > 10000:
                return result + [
                    CatalogConflict(
                        code="analysis_limit",
                        message="Too many interacting catalog rules. Consolidate the rules and validate again.",
                    )
                ]
            intersection = overlap(left.match, left.pattern, right.match, right.pattern)
            if intersection.overlaps is False:
                continue
            examples = [
                name
                for name in catalog_names
                if all(
                    matches(
                        rule,
                        ContainerInput(
                            kind="catalog", name=name, canonical_identity="overlap"
                        ),
                    )
                    for rule in (left, right)
                )
            ][:5]
            result.append(
                CatalogConflict(
                    code="rule_overlap"
                    if intersection.overlaps is True
                    else "uncertain_overlap",
                    message="Distinct catalog rules overlap. No action, domain or match type takes precedence; narrow or remove one rule."
                    if intersection.overlaps is True
                    else "Cannot verify overlap for these patterns. Use exact names or simpler, non-overlapping glob patterns.",
                    rules=[_ref(left), _ref(right)],
                    example_catalogs=examples,
                    possible_name=intersection.witness,
                    blocking=True,
                )
            )
            if len(result) >= 100:
                return result + [
                    CatalogConflict(
                        code="analysis_limit",
                        message="More overlapping rules require review. Correct the reported overlaps and validate again.",
                    )
                ]
    return result


def conflicts(
    settings: PolicyInput,
    catalog_names: tuple[str, ...] = (),
) -> list[CatalogConflict]:
    # Source-level assignments are checked as a complete policy, independently of visible inventory pages.
    rules = [
        r
        for r in settings.domain_rules
        if r.enabled and r.kind == "catalog" and r.parent_identity is None
    ]
    result = (
        _scope_conflicts(settings, catalog_names)
        if settings.catalog_review_enabled
        else []
    )
    exclusions = [
        r
        for r in settings.scope_rules
        if r.enabled
        and r.kind == "catalog"
        and r.parent_identity is None
        and r.action == "exclude"
    ]
    checked = 0
    for index, left in enumerate(rules):
        for right in rules[index + 1 :]:
            if left.logical_key and left.logical_key == right.logical_key:
                continue
            if (
                settings.catalog_review_enabled
                and left.logical_key
                and right.logical_key
            ):
                # Their complete scope rules were checked above, including equal domain assignments.
                continue
            same = (left.action, left.domain_id) == (right.action, right.domain_id)
            if (
                same
                and sum(issue.code == "compatible_overlap" for issue in result) >= 20
            ):
                continue
            checked += not same
            if checked > 10000:
                return result + [
                    CatalogConflict(
                        code="analysis_limit",
                        message="Too many interacting catalog patterns. Consolidate rules or use narrower exact boundaries.",
                    )
                ]
            match = overlap(left.match, left.pattern, right.match, right.pattern)
            if match.overlaps is False:
                continue
            examples = [
                name
                for name in catalog_names
                if all(
                    matches(
                        r,
                        ContainerInput(
                            kind="catalog", name=name, canonical_identity="overlap"
                        ),
                    )
                    for r in (left, right)
                )
                and not any(
                    matches(
                        r,
                        ContainerInput(
                            kind="catalog", name=name, canonical_identity="overlap"
                        ),
                    )
                    for r in exclusions
                )
                and (same or _execution_conflict(settings, name))
            ][:5]
            # A verified present-day witness confirms intersection even for analytically unsupported regexes.
            if match.overlaps is None and examples:
                match = Overlap(True, examples[0])
            shadowed = _shadowed(settings, left, right)
            if (
                match.witness
                and not same
                and not shadowed
                and not _execution_conflict(settings, match.witness)
            ):
                match = Overlap(True, examples[0]) if examples else Overlap(None)
            # An excluded example is not evidence of competing effective assignments outside that exclusion.
            if match.witness and any(
                matches(
                    r,
                    ContainerInput(
                        kind="catalog", name=match.witness, canonical_identity="overlap"
                    ),
                )
                for r in exclusions
            ):
                match = Overlap(True if examples else None, None)
            result.append(
                CatalogConflict(
                    code="shadowed"
                    if shadowed
                    else "compatible_overlap"
                    if same
                    else "uncertain_overlap"
                    if match.overlaps is None
                    else "domain_conflict",
                    message="Platform exclusions cover this overlap; neither assignment can make it eligible."
                    if shadowed
                    else "These rules have compatible Data Domain assignments wherever they overlap. Filter Group ownership is checked separately."
                    if same
                    else "Cannot verify overlap for these patterns. Use exact names or simpler, non-overlapping glob patterns."
                    if match.overlaps is None
                    else "Overlapping catalog rules assign incompatible domains. Narrow or correct the rules before saving.",
                    rules=[_ref(left), _ref(right)],
                    example_catalogs=examples,
                    possible_name=match.witness,
                    blocking=not (same or shadowed),
                )
            )
            if len(result) >= 100:
                return result + [
                    CatalogConflict(
                        code="analysis_limit",
                        message="More overlapping rules require review. Correct the reported overlaps and validate again.",
                    )
                ]
    return result


def validate_change(
    settings: PolicyInput,
    previous: PolicyInput | None = None,
    catalog_names: tuple[str, ...] = (),
) -> list[CatalogConflict]:
    # The entire candidate must be safe; unchanged conflicts never gain permission through a prior revision.
    return conflicts(settings, catalog_names)


def require_valid(issues: list[CatalogConflict]) -> None:
    # Direct API callers receive the same bounded, structured evidence shown by the editor.
    if any(issue.blocking for issue in issues):
        raise HTTPException(
            409,
            detail={
                "code": "catalog_rule_conflict",
                "message": "Catalog rules conflict or cannot be proven disjoint. Review the reported rules.",
                "issues": [i.model_dump() for i in issues if i.blocking],
            },
        )

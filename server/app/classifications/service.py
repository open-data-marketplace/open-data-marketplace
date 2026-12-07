"""Administrator-only direct decisions and dynamic, bounded confidentiality resolution."""

from collections import defaultdict, deque
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import (
    ContributionAction,
    ContributionSubject,
)
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    resource_contribution_scope,
)
from app.classifications import discovery
from app.classifications import repository as repo
from app.classifications.definitions import ClassificationTargetType as Kind
from app.classifications.model import Classification
from app.classifications.model import ClassificationAssignment as Assignment
from app.classifications.schemas import (
    AssignmentCreate,
    AssignmentPatch,
    AssignmentResponse,
    ClassificationAssignmentPage,
    ClassificationDiscoveryFilters,
    ClassificationPropagationSummary,
    ClassificationStatistic,
    ClassificationTargetSummary,
    EffectiveClassification,
    EffectiveLevel,
    ImpactChange,
    ImpactRequest,
    ImpactResponse,
    InheritanceSource,
)
from app.classifications.schemas import TargetReference as Target
from app.core.database.row_version import check_row_version
from app.tags.authorization import require_enabled_user
from app.users.model import User

MAX_SOURCES = 100
UNCLASSIFIED = EffectiveLevel(code="UNCLASSIFIED", rank=None)


def sort_key(target: Target) -> tuple[str, int]:
    # Stable ordering makes explanations and preview samples repeatable across query plans.
    return target.target_type.value, target.target_id


@dataclass
class Resolution:
    # Explanations retain one canonical path per highest-ranked source, bounded independently of graph size.
    level: EffectiveLevel
    paths: dict[Target, tuple[Target, ...]]
    truncated: bool = False


def load_graph(
    db: Session, starts: set[Target], *, reverse: bool
) -> tuple[set[Target], set[tuple[Target, Target]]]:
    # Breadth-first bulk frontiers share work across every requested target and terminate duplicate paths.
    nodes, edges, frontier = set(starts), set(), set(starts)
    while frontier:
        found = repo.inheritance_edges(db, frontier, reverse=reverse)
        edges.update(found)
        following = {source if reverse else target for source, target in found} - nodes
        nodes.update(following)
        if len(nodes) > repo.MAX_NODES or len(edges) > repo.MAX_EDGES:
            raise HTTPException(
                413, "Classification graph exceeds the supported request limit"
            )
        frontier = following
    return nodes, edges


def calculate(
    nodes: set[Target],
    edges: set[tuple[Target, Target]],
    direct: dict[Target, Assignment],
    replacement: tuple[Target, EffectiveLevel] | None = None,
) -> dict[Target, Resolution]:
    # A topological pass combines all five one-way rules once, instead of resolving each Asset recursively.
    outgoing: dict[Target, set[Target]] = defaultdict(set)
    incoming: dict[Target, set[Target]] = defaultdict(set)
    for source, target in edges:
        outgoing[source].add(target)
        incoming[target].add(source)
    degrees = {node: len(incoming[node]) for node in nodes}
    ready = deque(sorted((node for node in nodes if not degrees[node]), key=sort_key))
    resolved: dict[Target, Resolution] = {}
    while ready:
        node = ready.popleft()
        row = direct.get(node)
        level = (
            EffectiveLevel(code=row.classification.code, rank=row.classification.rank)
            if row
            else UNCLASSIFIED
        )
        if replacement is not None and node == replacement[0]:
            level = replacement[1]
        paths: dict[Target, tuple[Target, ...]] = {node: (node,)} if level.rank else {}
        truncated = False
        for parent in sorted(incoming[node], key=sort_key):
            previous = resolved[parent]
            if (previous.level.rank or 0) < (level.rank or 0):
                continue
            if (previous.level.rank or 0) > (level.rank or 0):
                level, paths, truncated = previous.level, {}, False
            truncated |= previous.truncated
            for origin, path in previous.paths.items():
                candidate = (*path, node)
                current = paths.get(origin)
                if current is None or (
                    len(candidate),
                    tuple(map(sort_key, candidate)),
                ) < (len(current), tuple(map(sort_key, current))):
                    paths[origin] = candidate
        if len(paths) > MAX_SOURCES:
            paths = {
                origin: paths[origin]
                for origin in sorted(paths, key=sort_key)[:MAX_SOURCES]
            }
            truncated = True
        resolved[node] = Resolution(level, paths, truncated)
        for child in sorted(outgoing[node], key=sort_key):
            degrees[child] -= 1
            if degrees[child] == 0:
                ready.append(child)
    if len(resolved) != len(nodes):
        # Unexpected graph corruption must not return a falsely permissive partial classification.
        raise HTTPException(409, "Invalid cyclic classification inheritance graph")
    return resolved


def describe_classifications(
    targets: list[Target],
    resolved: dict[Target, Resolution],
    direct: dict[Target, Assignment],
    readable: dict[Target, ClassificationTargetSummary],
    *,
    include_assignment_ids: bool = True,
) -> list[EffectiveClassification]:
    # Public and signed-in readers share winning paths, but disclose only wholly readable explanations.
    items = []
    for target in targets:
        result = resolved[target]
        inherited = {
            origin: path for origin, path in result.paths.items() if origin != target
        }
        visible = {
            origin: path
            for origin, path in inherited.items()
            if all(node in readable for node in path)
        }
        row = direct.get(target)
        items.append(
            EffectiveClassification(
                **target.model_dump(),
                direct_classification=EffectiveLevel(
                    code=row.classification.code, rank=row.classification.rank
                )
                if row
                else None,
                direct_assignment_id=row.id if row and include_assignment_ids else None,
                effective_classification=result.level,
                is_inherited=bool(inherited),
                inherited_from=[
                    InheritanceSource(
                        **readable[origin].model_dump(),
                        classification=result.level,
                        path=[readable[node] for node in visible[origin]],
                    )
                    for origin in sorted(visible, key=sort_key)
                ],
                sources_redacted=len(visible) != len(inherited),
                sources_truncated=result.truncated,
            )
        )
    return items


class ClassificationService:
    def __init__(self, db: Session, actor: User):
        # Alternate service callers retain exactly the same enabled-user checks as HTTP callers.
        require_enabled_user(actor)
        self.db, self.actor = db, actor

    def require_assignment_management(self) -> None:
        # Apply the same platform authority to direct assignments and impact diagnostics.
        if not policy.can_manage_classification_assignments(self.actor):
            raise HTTPException(
                403, "Only administrators can manage classification assignments"
            )

    def require_targets(self, targets: set[Target]) -> None:
        # Private CDEs and missing entities intentionally have the same response, including batch requests.
        if repo.matching_ids(self.db, targets, self.actor) != targets:
            raise HTTPException(404, "Classification target not found")

    def classification(self, identity: int) -> Classification:
        # Do not translate malformed or missing reference IDs into arbitrary levels.
        row = self.db.get(Classification, identity)
        if row is None:
            raise HTTPException(
                422, "classification_id must reference a fixed classification"
            )
        return row

    def commit(self) -> None:
        # Assignment and shared audit receipts commit together; stale writers cannot overwrite decisions.
        try:
            self.db.commit()
        except StaleDataError:
            self.db.rollback()
            raise HTTPException(
                412, "Classification assignment was changed by someone else"
            ) from None
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(
                409, "Classification assignment conflicts with existing data"
            ) from None

    def assignment(self, identity: int) -> Assignment:
        # Lock the reviewed decision and recheck target visibility before changing it.
        row = self.db.scalar(
            select(Assignment)
            .where(Assignment.id == identity)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise HTTPException(404, "Classification assignment not found")
        self.require_targets(
            {Target(target_type=Kind(row.target_type), target_id=row.target_id)}
        )
        return row

    def require_target_contribution(self, target: Target) -> None:
        # Domain assignments follow Catalog foundation; global Tags have no Data Domain.
        if target.target_type == Kind.TAG:
            return
        model = repo.MODELS[target.target_type]
        entity = self.db.get(
            model,
            target.target_id,
            with_for_update={"of": model},
            populate_existing=True,
        )
        if entity is None:
            raise HTTPException(404, "Classification target not found")
        scope = resource_contribution_scope(self.db, entity, fresh=True)
        require_contribution(
            self.db,
            self.actor,
            authorized=True,
            action=ContributionAction.RELATIONSHIPS,
            scopes=[
                ContributionScope(
                    ContributionSubject.CLASSIFICATION_ASSIGNMENT, scope.domain_id
                )
            ],
        )

    def assign_classification(self, data: AssignmentCreate) -> Assignment:
        # Authority is checked before any existence lookup, then the target lock closes deletion races.
        self.require_assignment_management()
        target = Target(target_type=data.target_type, target_id=data.target_id)
        self.require_targets({target})
        model = repo.MODELS[target.target_type]
        # Lock only the target, not optional metadata loaded through nullable joins.
        if self.db.get(model, target.target_id, with_for_update={"of": model}) is None:
            raise HTTPException(404, "Classification target not found")
        self.require_target_contribution(target)
        level = self.classification(data.classification_id)
        set_audit_actor(self.db, self.actor)
        row = Assignment(
            target_type=target.target_type.value,
            target_id=target.target_id,
            classification_id=level.id,
            created_by=self.actor.id,
        )
        self.db.add(row)
        self.commit()
        self.db.refresh(row)
        self.db.refresh(row, attribute_names=["classification"])
        return row

    def update_classification(
        self, identity: int, data: AssignmentPatch, expected: int | None
    ) -> Assignment:
        # Only the direct level changes; scope and original attribution are immutable request fields.
        self.require_assignment_management()
        row = self.assignment(identity)
        self.require_target_contribution(
            Target(target_type=Kind(row.target_type), target_id=row.target_id)
        )
        check_row_version(row.row_version, expected, "classification assignment")
        level = self.classification(data.classification_id)
        set_audit_actor(self.db, self.actor)
        row.classification_id = level.id
        self.commit()
        self.db.refresh(row)
        self.db.refresh(row, attribute_names=["classification"])
        return row

    def remove_classification(self, identity: int, expected: int | None) -> None:
        # Removing this decision exposes any remaining inherited level without touching the entity.
        self.require_assignment_management()
        row = self.assignment(identity)
        self.require_target_contribution(
            Target(target_type=Kind(row.target_type), target_id=row.target_id)
        )
        check_row_version(row.row_version, expected, "classification assignment")
        set_audit_actor(self.db, self.actor)
        self.db.delete(row)
        self.commit()

    def get_direct_classification(self, target: Target) -> Assignment | None:
        # A missing direct decision is meaningful and never silently defaults to Public.
        self.require_targets({target})
        return repo.direct_assignments(self.db, {target}).get(target)

    def list_assignments(
        self,
        target_type: Kind | None,
        target_id: int | None,
        classification_id: int | None,
        offset: int,
        limit: int,
    ) -> ClassificationAssignmentPage:
        # Shared query predicates protect both result rows and totals.
        rows, total = repo.list_assignments(
            self.db,
            self.actor,
            target_type,
            target_id,
            classification_id,
            offset,
            limit,
        )
        return ClassificationAssignmentPage(
            items=[AssignmentResponse.model_validate(row) for row in rows],
            total=total,
            offset=offset,
            limit=limit,
        )

    def get_effective_classification(self, target: Target) -> EffectiveClassification:
        # Single-target and overview calculations share the exact same bounded engine.
        return self.get_effective_classifications([target])[0]

    def get_effective_classifications(
        self, targets: list[Target]
    ) -> list[EffectiveClassification]:
        # Enforce request bounds for non-HTTP callers too, before traversing any relationships.
        if not 1 <= len(targets) <= 100:
            raise HTTPException(422, "Provide between 1 and 100 classification targets")
        requested = set(targets)
        self.require_targets(requested)
        nodes, edges = load_graph(self.db, requested, reverse=True)
        direct = repo.direct_assignments(self.db, nodes)
        resolved = calculate(nodes, edges, direct)
        readable = repo.target_summaries(self.db, nodes, self.actor)
        return describe_classifications(targets, resolved, direct, readable)

    def discovery_statistics(self) -> list[ClassificationStatistic]:
        # Enabled users see counts only for catalogue records in their established read scope.
        return discovery.statistics(self.db, self.actor)

    def discover(
        self, code: str, filters: ClassificationDiscoveryFilters
    ) -> discovery.ClassificationDiscoveryPage:
        # Route slugs accept hyphens while reference codes remain stable uppercase identifiers.
        level = self.db.scalar(
            select(Classification).where(
                Classification.code == code.replace("-", "_").upper()
            )
        )
        if level is None:
            raise HTTPException(404, "Classification not found")
        return discovery.search(self.db, self.actor, level, filters)

    def propagation_summary(self, target: Target) -> ClassificationPropagationSummary:
        # Only administrators may inspect an entire downstream footprint, including private governance records.
        self.require_assignment_management()
        effective = self.get_effective_classification(target)
        descendants: set[Target] = set()
        if effective.effective_classification.rank is not None:
            descendants, _ = load_graph(self.db, {target}, reverse=False)
            descendants.discard(target)
        # Graph discovery deduplicates Assets reached through both a tagged Product and a tagged CDE.
        return ClassificationPropagationSummary(
            **target.model_dump(),
            classification=effective.effective_classification,
            total=len(descendants),
            counts_by_type={
                kind.value: sum(item.target_type == kind for item in descendants)
                for kind in Kind
            },
        )

    def impact_preview(self, data: ImpactRequest) -> ImpactResponse:
        # Explore only possible descendants, then add their ancestors to compare complete effective levels.
        self.require_assignment_management()
        start = Target(target_type=data.target_type, target_id=data.target_id)
        self.require_targets({start})
        proposed = UNCLASSIFIED
        if data.classification_id is not None:
            classification = self.classification(data.classification_id)
            proposed = EffectiveLevel(
                code=classification.code, rank=classification.rank
            )
        descendants, _ = load_graph(self.db, {start}, reverse=False)
        nodes, edges = load_graph(self.db, descendants, reverse=True)
        direct = repo.direct_assignments(self.db, nodes)
        before = calculate(nodes, edges, direct)
        after = calculate(nodes, edges, direct, (start, proposed))
        changes = [
            ImpactChange(
                **target.model_dump(),
                previous=before[target].level,
                proposed=after[target].level,
            )
            for target in sorted(descendants, key=sort_key)
            if before[target].level != after[target].level
        ]
        # Name only the bounded sample using the existing authorized summary projection, never per-row queries.
        sample = changes[: data.sample_limit]
        summaries = repo.target_summaries(
            self.db,
            {
                Target(target_type=item.target_type, target_id=item.target_id)
                for item in sample
            },
            self.actor,
        )
        named_sample = []
        for item in sample:
            target = Target(target_type=item.target_type, target_id=item.target_id)
            summary = summaries.get(target)
            named_sample.append(
                item.model_copy(update=summary.model_dump()) if summary else item
            )
        return ImpactResponse(
            total=len(changes),
            counts_by_type={
                kind: sum(item.target_type == kind for item in changes) for kind in Kind
            },
            sample=named_sample,
            sample_truncated=len(changes) > data.sample_limit,
        )

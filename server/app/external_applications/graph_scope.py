"""Request-local SQL scope for shared technical relationship and lineage readers."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.assets.model import Asset, AssetRelationship


@contextmanager
def scoped_application_assets(db: Session, domain_id: int) -> Iterator[None]:
    # Apply effective-domain and scan visibility to aliases, counts, traversal and containment context before limits.
    options = [
        with_loader_criteria(
            Asset,
            lambda asset: (
                (asset.effective_domain_id == domain_id) & asset.scan_eligible.is_(True)
            ),
            include_aliases=True,
            propagate_to_loaders=False,
        ),
        with_loader_criteria(
            AssetRelationship,
            lambda edge: (
                edge.source_asset.has(
                    (Asset.effective_domain_id == domain_id)
                    & Asset.scan_eligible.is_(True)
                )
                & edge.target_asset.has(
                    (Asset.effective_domain_id == domain_id)
                    & Asset.scan_eligible.is_(True)
                )
            ),
            include_aliases=True,
            propagate_to_loaders=False,
        ),
    ]

    def restrict(execution: ORMExecuteState) -> None:
        # Refresh cached identities too, while keeping these restrictions from sticking to later human loads.
        if execution.is_select:
            execution.statement = execution.statement.options(
                *options
            ).execution_options(populate_existing=True)

    event.listen(db, "do_orm_execute", restrict)
    try:
        yield
    finally:
        # A scoped graph read must not change the behavior of another operation on the same Session.
        event.remove(db, "do_orm_execute", restrict)

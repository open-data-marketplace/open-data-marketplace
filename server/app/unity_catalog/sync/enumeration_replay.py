"""Bounded completeness receipts may share a transaction without sharing discovery authority."""

from collections.abc import Sequence

from pydantic import JsonValue
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app.unity_catalog.sync.staging_model import StagedConflict, StagedPopulation


def withheld_populations(
    db: Session, run_id: int, epoch: int, populations: Sequence[StagedPopulation]
) -> set[int]:
    # A parent/descendant identity conflict withholds each affected receipt, even inside a group.
    conflict = exists().where(
        StagedConflict.run_id == run_id,
        StagedConflict.epoch == epoch,
        or_(
            StagedConflict.locator.is_(None),
            StagedPopulation.locator.is_(None),
            StagedConflict.locator == StagedPopulation.locator,
            func.left(StagedConflict.locator, func.length(StagedPopulation.locator) + 1)
            == StagedPopulation.locator + "/",
            func.left(StagedPopulation.locator, func.length(StagedConflict.locator) + 1)
            == StagedConflict.locator + "/",
        ),
    )
    return set(
        db.scalars(
            select(StagedPopulation.id).where(
                StagedPopulation.id.in_([pop.id for pop in populations]),
                conflict,
            )
        )
    )


def compatible(
    first: StagedPopulation,
    candidate: StagedPopulation,
    *,
    excluded_catalogs: bool,
    withheld: set[int],
) -> bool:
    # The caller already restricts every candidate to one accepted parent run/epoch and ordered cursor.
    if (first.run_id, first.epoch, first.operation, first.status, first.diagnostic) != (
        candidate.run_id,
        candidate.epoch,
        candidate.operation,
        candidate.status,
        candidate.diagnostic,
    ):
        return False
    if first.catalog == candidate.catalog:
        return True
    # Only negative catalog-scope evidence may cross catalog names. It grants no completeness or missing authority.
    return excluded_catalogs and all(
        pop.operation == "schemas"
        and pop.status == "excluded"
        and pop.schema_name is None
        and pop.catalog is not None
        and pop.locator is not None
        and pop.kinds == ["schema"]
        and pop.id not in withheld
        for pop in (first, candidate)
    )


def evidence(pop: StagedPopulation, withheld: set[int]) -> dict[str, JsonValue]:
    # Persist exactly the accepted replay interpretation, including ambiguity withholding.
    return {
        "container_identity": pop.locator,
        "asset_type_codes": list(pop.kinds),
        "status": "incomplete" if pop.id in withheld else pop.status,
        "diagnostic": "ambiguous_identity" if pop.id in withheld else pop.diagnostic,
    }

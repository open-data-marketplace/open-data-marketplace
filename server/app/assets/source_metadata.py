"""Keep provider observations separate from Marketplace stewardship intent."""

from pydantic import JsonValue
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.connectors.models import DiscoveredAsset


def provider_fields(
    previous: dict[str, JsonValue],
    item: DiscoveredAsset,
    *,
    new: bool,
    retain_unavailable: bool = True,
) -> dict[str, JsonValue]:
    # Absent provenance never proves that an existing description belongs to the provider.
    ownership = previous.get("field_ownership")
    fields = dict(ownership) if isinstance(ownership, dict) else {}
    if new or retain_unavailable:
        fields.setdefault("description", "source" if new else "preserved")
    # SQL may fill unavailable provider text, but a later nonempty REST observation regains primary authority.
    if fields.get("description") == "sql" and item.description:
        fields["description"] = "source"
    result = dict(previous) if retain_unavailable else {}
    if fields:
        result["field_ownership"] = fields
    # Keep each connector's existing structural replacement rules; a missing comment always preserves the last observation.
    for key, incoming in (
        ("properties", item.metadata_json or {}),
        ("attributes", item.attributes),
    ):
        old = previous.get(key) if retain_unavailable else None
        result[key] = {**(old if isinstance(old, dict) else {}), **incoming}
    if "description" in item.model_fields_set:
        result["source_description"] = item.description
    elif "source_description" in previous:
        result["source_description"] = previous["source_description"]
    return result


# Existing Unity callers keep their established import while other adapters use the neutral contract.
unity_fields = provider_fields


@event.listens_for(Session, "before_flush", insert=True)
def retain_steward_intent(db: Session, _context: object, _instances: object) -> None:
    # All ordinary authorized writes, including publication, claim changed descriptions; scanner writes do not.
    if db.info.get("scan_lease"):
        return
    for asset in db.dirty:
        if not isinstance(asset, Asset) or asset.origin != "discovered":
            continue
        metadata = dict(asset.metadata_json or {})
        source = metadata.get("_source_sync")
        if not isinstance(source, dict) or (
            source.get("connector_type") != "unity_catalog"
            and not isinstance(source.get("field_ownership"), dict)
        ):
            continue
        state = inspect(asset)
        if state.attrs.description.history.has_changes():
            owner = dict(source)
            current = owner.get("field_ownership")
            owner["field_ownership"] = {
                **(current if isinstance(current, dict) else {}),
                "description": "steward",
            }
            metadata["_source_sync"] = owner
        # A person's later lifecycle choice supersedes any earlier synchronization-owned missing receipt.
        if state.attrs.status.history.has_changes() and asset.status != "missing":
            metadata.pop("_lifecycle_before_missing", None)
        if metadata != asset.metadata_json:
            asset.metadata_json = metadata

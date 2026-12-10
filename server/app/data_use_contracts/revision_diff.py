"""Deterministic semantic comparisons over stable Product, Table and Column identities."""

import json
from collections.abc import Mapping
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import JsonValue

from app.data_use_contracts.filter_predicates import (
    FilterComparison,
    FilterExpression,
    FilterGroup,
)
from app.data_use_contracts.models import DataUseContractRevision
from app.data_use_contracts.odcs_metadata import shared_document_properties
from app.data_use_contracts.policies import AccessPolicies, Author
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    ColumnChanges,
    ColumnPolicy,
    ColumnSnapshot,
    ProductChanges,
    ProductConditions,
    RevisionComparison,
    RowFilterPolicy,
    ScopeSnapshot,
    SemanticChange,
    TableAccessDecision,
    TableChanges,
    TableSnapshot,
)
from app.data_use_contracts.revisions import canonical_hash


def semantic_value(value: JsonValue) -> JsonValue:
    # Arrays are compared by value, never by position; identity grouping happens before this normalization.
    if isinstance(value, dict):
        return {key: semantic_value(item) for key, item in sorted(value.items())}
    if isinstance(value, list):
        return sorted(
            (semantic_value(item) for item in value),
            key=lambda item: json.dumps(item, sort_keys=True),
        )
    return value


def semantic_equal(left: JsonValue, right: JsonValue) -> bool:
    # JSON booleans, integers and floats remain distinct even when Python considers their values equal.
    return canonical_hash(semantic_value(left)) == canonical_hash(semantic_value(right))


def stored_policy_document(policies: AccessPolicies) -> AccessPolicyDocument:
    # Historical flat filters remain readable; missing filter IDs use deterministic content identities.
    columns, filters, conditions, tables = [], [], [], []
    for product in policies.products:
        conditions.append(
            ProductConditions(
                data_product_id=product.data_product_id, conditions=product.conditions
            )
        )
        for table in product.tables:
            if table.action is not None:
                tables.append(
                    TableAccessDecision(
                        data_product_id=product.data_product_id,
                        table_asset_id=table.table_asset_id,
                        action=table.action,
                        reason=table.reason or product.reason,
                    )
                )
            for column in table.columns:
                mask = column.mask
                columns.append(
                    ColumnPolicy(
                        data_product_id=product.data_product_id,
                        table_asset_id=table.table_asset_id,
                        column_asset_id=column.column_asset_id,
                        action=column.action,
                        masking_policy_id=mask.policy_id if mask else None,
                        masking_policy_version=mask.version if mask else None,
                        parameters=mask.parameters if mask else {},
                        expected_output_type=mask.expected_output_type
                        if mask
                        else None,
                        reason=column.reason
                        or (mask.reason if mask else product.reason),
                    )
                )
            for row in table.row_filters:
                expression = row.expression
                if expression is None:
                    leaves: list[FilterExpression] = [
                        FilterComparison.model_validate(
                            {
                                "op": {"ge": "gte", "le": "lte"}.get(
                                    item.operator, item.operator
                                ),
                                "column_asset_id": item.column_asset_id,
                                "parameter": item.parameter,
                            }
                        )
                        for item in row.predicates
                    ]
                    expression = (
                        leaves[0]
                        if len(leaves) == 1
                        else FilterGroup(op=row.combinator, arguments=leaves)
                    )
                from app.data_use_contracts.filter_predicates import comparisons

                filters.append(
                    RowFilterPolicy(
                        filter_id=UUID(row.filter_id)
                        if row.filter_id
                        else uuid5(
                            NAMESPACE_URL,
                            f"duc-filter:{product.data_product_id}:{canonical_hash(row.model_dump(mode='json'))}",
                        ),
                        data_product_id=product.data_product_id,
                        table_asset_id=table.table_asset_id,
                        predicate=expression,
                        referenced_column_asset_ids=sorted(
                            {item.column_asset_id for item in comparisons(expression)}
                        ),
                        parameters=row.parameters,
                        reason=row.reason,
                    )
                )
    return AccessPolicyDocument(
        tables=tables,
        columns=columns,
        row_filters=filters,
        product_conditions=conditions,
        shared_conditions=policies.shared_conditions,
    )


def snapshot(revision: DataUseContractRevision | None) -> ScopeSnapshot:
    # A historical revision without bindings is explicitly partial, never reconstructed from today's catalogue.
    if revision is None:
        return ScopeSnapshot(bindings_complete=True, policies=AccessPolicyDocument())
    metadata = revision.request_context.get("revision_request")
    if isinstance(metadata, dict) and isinstance(metadata.get("scope_snapshot"), dict):
        return ScopeSnapshot.model_validate(metadata["scope_snapshot"])
    policies = AccessPolicies.model_validate(revision.addendums)
    tables = [
        TableSnapshot(
            data_product_id=product.data_product_id,
            table_asset_id=table.table_asset_id,
            odcs_object_id=None,
            canonical_location=None,
            classification_code=None,
            columns=[
                ColumnSnapshot(
                    column_asset_id=column.column_asset_id,
                    odcs_property_id=None,
                    canonical_location=None,
                    classification_code=None,
                )
                for column in table.columns
            ],
        )
        for product in policies.products
        for table in product.tables
    ]
    return ScopeSnapshot(
        bindings_complete=False,
        policies=stored_policy_document(policies),
        tables=tables,
        document_properties=shared_document_properties(revision.odcs_document),
    )


def product_value(scope: ScopeSnapshot, product_id: int) -> dict[str, JsonValue]:
    # The same stable projection drives diff grouping and owner-scope authorization.
    return {
        # Default Include remains byte-compatible with previously signed Product scopes.
        **(
            {
                "table_decisions": [
                    t.model_dump(mode="json", exclude={"reason"})
                    for t in scope.policies.tables
                    if t.data_product_id == product_id and t.action == "exclude"
                ]
            }
            if any(
                t.data_product_id == product_id and t.action == "exclude"
                for t in scope.policies.tables
            )
            else {}
        ),
        **(
            {
                "bundle_inventory": [
                    binding.model_dump(mode="json")
                    for binding in scope.bundles
                    if binding.data_product_id == product_id
                ],
                "bundle_decisions": [
                    decision.model_dump(mode="json", exclude={"reason"})
                    for decision in scope.policies.bundles
                    if decision.data_product_id == product_id
                ],
            }
            if any(b.data_product_id == product_id for b in scope.bundles)
            else {}
        ),
        "tables": [
            table.model_dump(mode="json")
            for table in scope.tables
            if table.data_product_id == product_id
        ],
        "columns": [
            column.model_dump(mode="json")
            for column in scope.policies.columns
            if column.data_product_id == product_id
        ],
        "row_filters": [
            row.model_dump(mode="json")
            for row in scope.policies.row_filters
            if row.data_product_id == product_id
        ],
        "conditions": [
            condition.model_dump(mode="json")
            for condition in scope.policies.product_conditions
            if condition.data_product_id == product_id
        ],
    }


def product_ids(scope: ScopeSnapshot) -> set[int]:
    # Policy-only scopes and ODCS bindings both participate in ownership checks.
    return (
        {t.data_product_id for t in scope.tables}
        | {b.data_product_id for b in scope.bundles}
        | {b.data_product_id for b in scope.policies.bundles}
        | {t.data_product_id for t in scope.policies.tables}
        | {c.data_product_id for c in scope.policies.columns}
        | {r.data_product_id for r in scope.policies.row_filters}
        | {p.data_product_id for p in scope.policies.product_conditions}
    )


def compare_scopes(
    before: ScopeSnapshot,
    after: ScopeSnapshot,
    actor: Author,
    reason: str | None,
    provenance: Mapping[int, tuple[Author | None, str | None]] | None = None,
) -> tuple[list[ProductChanges], list[SemanticChange]]:
    # Changes are emitted in ID/field order so repeated comparisons produce identical responses.
    change_actor: Author | None = actor
    change_reason = reason

    def change(
        kind: str, field: str, old: JsonValue, new: JsonValue, why: str | None = None
    ) -> SemanticChange:
        # Retain reviewed before/after structures, actor and available business explanation.
        return SemanticChange(
            change_type=kind,
            field=field,
            before=old,
            after=new,
            actor=change_actor,
            reason=change_reason if why is None else why,
        )

    metadata_complete = before.bindings_complete and after.bindings_complete
    products = []
    for product_id in sorted(product_ids(before) | product_ids(after)):
        change_actor, change_reason = (provenance or {}).get(
            product_id, (actor, reason)
        )
        product = ProductChanges(data_product_id=product_id)
        prior_bindings = {
            b.bundle_asset_id: b
            for b in before.bundles
            if b.data_product_id == product_id
        }
        next_bindings = {
            b.bundle_asset_id: b
            for b in after.bundles
            if b.data_product_id == product_id
        }
        for bundle_id in sorted(prior_bindings.keys() | next_bindings.keys()):
            old_binding, new_binding = (
                prior_bindings.get(bundle_id),
                next_bindings.get(bundle_id),
            )
            if old_binding != new_binding:
                product.changes.append(
                    change(
                        "bundle_added"
                        if old_binding is None
                        else "bundle_removed"
                        if new_binding is None
                        else "bundle_binding_changed",
                        f"bundles/{bundle_id}/binding",
                        old_binding.model_dump(mode="json") if old_binding else None,
                        new_binding.model_dump(mode="json") if new_binding else None,
                    )
                )
        old_bundles = {
            b.bundle_asset_id: b
            for b in before.policies.bundles
            if b.data_product_id == product_id
        }
        new_bundles = {
            b.bundle_asset_id: b
            for b in after.policies.bundles
            if b.data_product_id == product_id
        }
        for bundle_id in sorted(old_bundles.keys() | new_bundles.keys()):
            old, new = old_bundles.get(bundle_id), new_bundles.get(bundle_id)
            if (old.action if old else None) != (new.action if new else None):
                product.changes.append(
                    change(
                        "bundle_decision_changed",
                        f"bundles/{bundle_id}",
                        old.model_dump(mode="json") if old else None,
                        new.model_dump(mode="json") if new else None,
                    )
                )
        old_conditions = next(
            (
                p.conditions
                for p in before.policies.product_conditions
                if p.data_product_id == product_id
            ),
            [],
        )
        new_conditions = next(
            (
                p.conditions
                for p in after.policies.product_conditions
                if p.data_product_id == product_id
            ),
            [],
        )
        if not semantic_equal(list(old_conditions), list(new_conditions)):
            product.changes.append(
                change(
                    "usage_restrictions_changed",
                    "conditions",
                    list(old_conditions),
                    list(new_conditions),
                )
            )
        old_tables = {
            t.table_asset_id: t
            for t in before.tables
            if t.data_product_id == product_id
        }
        new_tables = {
            t.table_asset_id: t for t in after.tables if t.data_product_id == product_id
        }
        # Policy-only tables still get a stable grouping even for unbound historical revisions.
        table_ids = (
            set(old_tables)
            | set(new_tables)
            | {
                t.table_asset_id
                for t in [*before.policies.tables, *after.policies.tables]
                if t.data_product_id == product_id
            }
            | {
                c.table_asset_id
                for c in [*before.policies.columns, *after.policies.columns]
                if c.data_product_id == product_id
            }
            | {
                r.table_asset_id
                for r in [*before.policies.row_filters, *after.policies.row_filters]
                if r.data_product_id == product_id
            }
        )
        for table_id in sorted(table_ids):
            table = TableChanges(table_asset_id=table_id)
            # A table exclusion is distinct from an included table with every column excluded.
            old_access = next(
                (
                    t
                    for t in before.policies.tables
                    if t.data_product_id == product_id and t.table_asset_id == table_id
                ),
                None,
            )
            new_access = next(
                (
                    t
                    for t in after.policies.tables
                    if t.data_product_id == product_id and t.table_asset_id == table_id
                ),
                None,
            )
            old_action = old_access.action if old_access else "include"
            new_action = new_access.action if new_access else "include"
            if old_action != new_action:
                table.changes.append(
                    change(
                        "table_access_changed",
                        "table_access",
                        old_action,
                        new_action,
                        new_access.reason if new_access else change_reason,
                    )
                )
            old_table, new_table = old_tables.get(table_id), new_tables.get(table_id)
            if metadata_complete and (old_table is None) != (new_table is None):
                table.changes.append(
                    change(
                        "table_added" if new_table else "table_removed",
                        "table",
                        old_table.model_dump(mode="json") if old_table else None,
                        new_table.model_dump(mode="json") if new_table else None,
                    )
                )
            elif metadata_complete and old_table and new_table:
                for field in (
                    "canonical_location",
                    "classification_code",
                    "logical_type",
                    "physical_type",
                    "odcs_object_id",
                    "properties",
                ):
                    old, new = (
                        old_table.model_dump(mode="json")[field],
                        new_table.model_dump(mode="json")[field],
                    )
                    if not semantic_equal(old, new):
                        kind = (
                            "classification_obligations_changed"
                            if field == "classification_code"
                            else f"{field}_changed"
                        )
                        table.changes.append(change(kind, field, old, new))
            old_columns = (
                {c.column_asset_id: c for c in old_table.columns} if old_table else {}
            )
            new_columns = (
                {c.column_asset_id: c for c in new_table.columns} if new_table else {}
            )
            old_policies = {
                c.column_asset_id: c
                for c in before.policies.columns
                if c.data_product_id == product_id and c.table_asset_id == table_id
            }
            new_policies = {
                c.column_asset_id: c
                for c in after.policies.columns
                if c.data_product_id == product_id and c.table_asset_id == table_id
            }
            for column_id in sorted(
                set(old_columns)
                | set(new_columns)
                | set(old_policies)
                | set(new_policies)
            ):
                column = ColumnChanges(column_asset_id=column_id, changes=[])
                old_column, new_column = (
                    old_columns.get(column_id),
                    new_columns.get(column_id),
                )
                if metadata_complete and (old_column is None) != (new_column is None):
                    column.changes.append(
                        change(
                            "column_added" if new_column else "column_removed",
                            "column",
                            old_column.model_dump(mode="json") if old_column else None,
                            new_column.model_dump(mode="json") if new_column else None,
                        )
                    )
                elif metadata_complete and old_column and new_column:
                    for field in (
                        "canonical_location",
                        "classification_code",
                        "logical_type",
                        "physical_type",
                        "odcs_property_id",
                        "properties",
                    ):
                        old, new = (
                            old_column.model_dump(mode="json")[field],
                            new_column.model_dump(mode="json")[field],
                        )
                        if not semantic_equal(old, new):
                            column.changes.append(
                                change(
                                    "classification_obligations_changed"
                                    if field == "classification_code"
                                    else f"{field}_changed",
                                    field,
                                    old,
                                    new,
                                )
                            )
                old_policy, new_policy = (
                    old_policies.get(column_id),
                    new_policies.get(column_id),
                )
                if not semantic_equal(
                    old_policy.model_dump(mode="json") if old_policy else None,
                    new_policy.model_dump(mode="json") if new_policy else None,
                ):
                    kind = (
                        f"{old_policy.action}_to_{new_policy.action}"
                        if old_policy
                        and new_policy
                        and old_policy.action != new_policy.action
                        else "masking_policy_changed"
                        if old_policy
                        and new_policy
                        and old_policy.action == new_policy.action == "mask"
                        else "column_policy_changed"
                    )
                    column.changes.append(
                        change(
                            kind,
                            "access_policy",
                            old_policy.model_dump(mode="json") if old_policy else None,
                            new_policy.model_dump(mode="json") if new_policy else None,
                            new_policy.reason if new_policy else change_reason,
                        )
                    )
                if column.changes:
                    table.columns.append(column)
            # Filter UUIDs identify modifications; predicate/parameter ordering cannot move the change.
            old_filters = {
                str(r.filter_id): r
                for r in before.policies.row_filters
                if r.data_product_id == product_id and r.table_asset_id == table_id
            }
            new_filters = {
                str(r.filter_id): r
                for r in after.policies.row_filters
                if r.data_product_id == product_id and r.table_asset_id == table_id
            }
            for identity in sorted(set(old_filters) | set(new_filters)):
                old, new = old_filters.get(identity), new_filters.get(identity)
                old_json, new_json = (
                    old.model_dump(mode="json") if old else None,
                    new.model_dump(mode="json") if new else None,
                )
                if not semantic_equal(old_json, new_json):
                    kind = (
                        "row_filter_added"
                        if old is None
                        else "row_filter_removed"
                        if new is None
                        else "row_filter_modified"
                    )
                    table.changes.append(
                        change(
                            kind,
                            f"row_filters/{identity}",
                            old_json,
                            new_json,
                            new.reason if new else change_reason,
                        )
                    )
            if table.changes or table.columns:
                product.tables.append(table)
        if product.changes or product.tables:
            products.append(product)
    change_actor, change_reason = actor, reason
    shared = []
    if not semantic_equal(
        list(before.policies.shared_conditions), list(after.policies.shared_conditions)
    ):
        shared.append(
            change(
                "usage_restrictions_changed",
                "shared_conditions",
                list(before.policies.shared_conditions),
                list(after.policies.shared_conditions),
            )
        )
    for key in sorted(
        (set(before.document_properties) | set(after.document_properties))
        - {"version", "status"}
    ):
        old, new = (
            before.document_properties.get(key),
            after.document_properties.get(key),
        )
        if not semantic_equal(old, new):
            shared.append(
                change(
                    "usage_restrictions_changed"
                    if key == "description"
                    else "document_metadata_changed",
                    key,
                    old,
                    new,
                )
            )
    return products, shared


def compare_revisions(
    before: DataUseContractRevision | None, after: DataUseContractRevision
) -> RevisionComparison:
    # No catalogue reads enter a historical comparison; incomplete legacy bindings are explicit.
    left, right = snapshot(before), snapshot(after)
    actor = Author(user_id=after.created_by_user_id, agent_id=after.created_by_agent_id)
    # Non-adjacent comparisons retain the recorded product author instead of blaming the last DUC event actor.
    recorded = AccessPolicies.model_validate(after.addendums)
    provenance: dict[int, tuple[Author | None, str | None]] = {
        product.data_product_id: (product.author, product.reason)
        for product in recorded.products
    }
    adjacent = before is None or after.parent_revision_id == before.id
    if not adjacent:
        # A removed scope has no target author snapshot; do not attribute its removal to another owner's event.
        for identity in product_ids(left) | product_ids(right):
            provenance.setdefault(identity, (None, None))
    products, shared = compare_scopes(
        left, right, actor, after.change_summary, provenance
    )
    if not adjacent:
        # Shared field changes across several events need provenance that was not persisted per field.
        for item in shared:
            item.actor = None
            item.reason = None
    complete = left.bindings_complete and right.bindings_complete
    if (
        not complete
        and before is not None
        and not semantic_equal(
            before.odcs_document.get("schema"), after.odcs_document.get("schema")
        )
    ):
        shared.append(
            SemanticChange(
                change_type="unmapped_schema_changed",
                field="schema",
                before=before.odcs_document.get("schema"),
                after=after.odcs_document.get("schema"),
                actor=actor,
                reason=after.change_summary,
            )
        )
    return RevisionComparison(
        from_revision_id=before.id if before else None,
        to_revision_id=after.id,
        complete=complete,
        products=products,
        shared_changes=shared,
        limitations=[]
        if complete
        else [
            "Historical revisions without validated Asset bindings cannot provide complete ODCS type/location/classification comparisons"
        ],
    )

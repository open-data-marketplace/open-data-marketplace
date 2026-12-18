"""Generate semantic capabilities from the real registry; never authorize or execute joins."""

from collections.abc import Mapping
from typing import Literal, cast, get_type_hints

from fastmcp.tools import Tool
from pydantic import BaseModel, Field

from app.external_agents.access_policy import access_facts
from app.external_agents.permissions import (
    API_POLICY_TOOLS,
    CALLER_READ_TOOLS,
    GLOBAL_READ_TOOLS,
    GLOSSARY_WRITE_TOOLS,
    ISSUE_API_TOOLS,
    LINEAGE_WRITE_TOOLS,
    QUALITY_CHECK_CREATE,
    SUPPORTED_PERMISSIONS,
    TERM_WORKSPACE_TOOLS,
)
from app.mcp.naming import IMPLEMENTATION_NAMES, TOOL_ACTION_EXCEPTIONS, primary_subject

Subject = Literal[
    "Data Management",
    "Data Products",
    "Use Cases",
    "Data Quality",
    "Data Domains",
    "Data Assets",
    "Application Domains",
    "Tags",
    "Classifications",
    "Data Issues",
    "Source Systems",
    "Business Terms",
    "Glossaries",
    "Critical Data Elements",
]

# These annotations supply entity meaning only; signatures, paths and types come from schemas.
IDENTIFIERS = {
    "data_product_id": "data_product",
    "data_product_ids": "data_product",
    "linked_data_product_ids": "data_product",
    "asset_id": "data_asset",
    "data_asset_id": "data_asset",
    "root_asset_id": "data_asset",
    "use_case_id": "use_case",
    "use_case_ids": "use_case",
    "business_term_id": "business_term",
    "business_term_ids": "business_term",
    "cde_id": "critical_data_element",
    "data_issue_id": "data_issue",
    "issue_id": "data_issue",
    "data_quality_check_id": "data_quality_check",
    "check_id": "data_quality_check",
    "execution_id": "data_quality_execution",
    "result_id": "data_quality_result",
    "source_system_id": "source_system",
    "source_system_ids": "source_system",
    "domain_id": "data_domain",
    "domain_ids": "data_domain",
    "data_domain_id": "data_domain",
    "application_domain_id": "application_domain",
    "glossary_id": "glossary",
    "glossary_ids": "glossary",
    "contract_id": "data_use_contract",
    "owner_id": "user",
    "owner_ids": "user",
    "user_id": "user",
    "data_owner_id": "user",
    "glossary_owner_id": "user",
    "business_term_owner_id": "user",
    "use_case_owner_id": "user",
    "data_product_owner_id": "user",
    "metric_id": "metric_definition",
    "kpi_key": "maturity_indicator",
    "kpi_keys": "maturity_indicator",
}
ENTITY_ALIASES = {"asset": "data_asset", "domain": "data_domain"}
SUBJECTS: dict[str, Subject] = {
    "data_management": "Data Management",
    "data_product": "Data Products",
    "use_case": "Use Cases",
    "data_asset": "Data Assets",
    "business_term": "Business Terms",
    "critical_data_element": "Critical Data Elements",
    "data_quality_check": "Data Quality",
    "data_quality_execution": "Data Quality",
    "data_quality_result": "Data Quality",
    "data_issue": "Data Issues",
    "source_system": "Source Systems",
    "data_domain": "Data Domains",
    "application_domain": "Application Domains",
    "glossary": "Glossaries",
    "tag": "Tags",
    "classification": "Classifications",
}
# A model's anonymous id needs a semantic annotation; unrelated integer IDs remain unclassified.
MODEL_IDENTITIES = {
    "DataQualityCheckRead": "data_quality_check",
    "DataQualityResultRead": "data_quality_result",
    "ExecutionContext": "data_quality_execution",
    "IssueSummary": "data_issue",
    "IssueDetail": "data_issue",
    "IssueListItem": "data_issue",
    "AssetSearchDataProduct": "data_product",
    "CreateUseCaseResponse": "use_case",
    "SourceSystemSummary": "source_system",
    "AssetReference": "data_asset",
    "ApplicationRelatedAsset": "data_asset",
    "AssetContext": "data_asset",
    "ParentAssetContext": "data_asset",
    "ProductContext": "data_product",
    "TermContext": "business_term",
}


REFERENCE_ROLES = {
    "associated_business_terms": "business_term",
    "associated_assets": "data_asset",
    "lowest_scoring_assets": "data_asset",
    "relevant_assets": "data_asset",
    "relevant_checks": "data_quality_check",
    "critical_failures": "data_quality_check",
    "associated_products": "data_product",
    "unassessed_products": "data_product",
}
# These unary producer annotations distinguish populated roles in a shared result schema.
ACTIVE_REFERENCE_ROLES = {
    "cde_list_product_quality_gaps": (
        "associated_business_terms",
        "associated_assets",
    ),
    "data_product_list_quality_gaps": ("associated_assets",),
    "data_product_list_low_quality": (
        "lowest_scoring_assets",
        "relevant_assets",
        "relevant_checks",
        "critical_failures",
    ),
    "source_system_list_quality_gaps": ("associated_assets",),
    "use_case_list_quality_risks": (
        "associated_products",
        "unassessed_products",
        "relevant_assets",
        "relevant_checks",
        "critical_failures",
    ),
}


class Identifier(BaseModel):
    """A field is navigable only when both schema type and entity meaning are established."""

    path: str
    entity_type: str
    value_type: Literal["integer", "string"]
    many: bool = False
    required: bool = False
    navigation_verified: bool = True
    discriminator: str | None = None
    discriminator_value: str | None = None


class ToolRelationship(BaseModel):
    producer: str
    output_field: str
    consumer: str
    input_field: str
    entity_type: str
    consumer_identifier_required: bool = False
    transformation: Literal["identity", "fan_out", "wrap_list", "fan_out_wrap_list"]
    producer_discriminator: str | None = None
    producer_value: str | None = None
    consumer_discriminator: str | None = None
    consumer_value: str | None = None
    additional_required_inputs: list[str] = Field(default_factory=list)
    preconditions: tuple[str, ...] = (
        "Skip nulls; validate consumer constraints; independently authorize the next call.",
    )


class Capability(BaseModel):
    name: str
    action: str
    primary_subject: Subject
    capabilities: list[str]
    accepted_entity_types: list[str]
    produced_entity_types: list[str]
    required_identifiers: list[Identifier]
    returned_identifiers: list[Identifier]
    authorization: list[str]
    access: list[dict[str, object]] = Field(default_factory=list)
    side_effect: Literal["read_only", "mutating"]
    completeness_fields: list[str]
    completeness: str
    downstream: list[ToolRelationship] = Field(default_factory=list)
    # Schema-derived selectors keep metric subjects separate from analytical Domain filters.
    subject_variants: dict[str, Subject] = Field(default_factory=dict)


def _resolve(node: dict, root: dict) -> dict:
    # Dereference local definitions only; a schema never authorizes an external fetch.
    seen = set()
    while "$ref" in node:
        if node["$ref"] in seen or not node["$ref"].startswith("#/"):
            raise ValueError("Invalid recursive or external schema reference")
        seen.add(node["$ref"])
        path = node["$ref"].removeprefix("#/").split("/")
        value = root
        for key in path:
            value = value[key]
        node = value
    return node


def fields(schema: dict) -> dict[str, dict]:
    """Flatten local refs, unions and bounded array paths without losing semantic guards."""
    result: dict[str, dict] = {}

    def visit(
        node: dict, path: str, required: bool, ancestors: tuple[str, ...] = ()
    ) -> None:
        # Recursive schemas are not unbounded graph-expansion instructions.
        ref = node.get("$ref")
        if ref and ref in ancestors:
            return
        node = _resolve(node, schema)
        ancestors = (*ancestors, ref) if ref else ancestors
        if "anyOf" in node or "oneOf" in node:
            variants = [
                _resolve(variant, schema)
                for variant in node.get("anyOf", node.get("oneOf", []))
                if variant.get("type") != "null"
            ]
            if variants and all(
                "enum" in variant or "const" in variant for variant in variants
            ):
                choices = list(
                    dict.fromkeys(
                        value
                        for variant in variants
                        for value in (
                            [variant["const"]]
                            if "const" in variant
                            else variant["enum"]
                        )
                    )
                )
                result[path] = {
                    "type": variants[0].get("type"),
                    "enum": choices,
                    "required_field": required,
                }
                return
            for variant in node.get("anyOf", node.get("oneOf", [])):
                if variant.get("type") != "null":
                    visit(variant, path, False, ancestors)
            return
        result[path] = {**node, "required_field": required}
        if node.get("type") == "array":
            visit(node.get("items", {}), path + "[]", required, ancestors)
        for name, child in node.get("properties", {}).items():
            visit(
                child,
                f"{path}.{name}" if path else name,
                required and name in node.get("required", []),
                ancestors,
            )

    visit(schema, "", True)
    return result


def identifiers(
    schema: dict,
    *,
    tool_name: str = "",
    output: bool = False,
    model_titles: dict[str, str] | None = None,
) -> list[Identifier]:
    """Recognize verified identity concepts, never arbitrary name/id lookalikes or prose."""
    flat = fields(schema)
    result = []
    for path, node in flat.items():
        if node.get("type") not in {"integer", "string"}:
            continue
        parent, _, name = path.rpartition(".")
        name = name.removesuffix("[]")
        sibling_path = (parent + "." if parent else "") + "entity_type"
        sibling = flat.get(sibling_path, {})
        kinds = [sibling["const"]] if "const" in sibling else sibling.get("enum", [])
        if name in {"id", "entity_id", "subject_id"}:
            # Issue subjects use the real subject_type discriminator, not a guessed label.
            if not kinds and name == "subject_id":
                sibling_path = (parent + "." if parent else "") + "subject_type"
                sibling = flat.get(sibling_path, {})
                kinds = sibling.get("enum", [])
            if not kinds:
                title = flat.get(parent, {}).get("title") or (model_titles or {}).get(
                    parent
                )
                if title in MODEL_IDENTITIES:
                    kinds = [MODEL_IDENTITIES[title]]
        elif name in IDENTIFIERS:
            kinds = [IDENTIFIERS[name]]
            sibling = {}
        elif name == "key" and flat.get(parent, {}).get("title") == "KPIDefinition":
            kinds = ["maturity_indicator"]
            sibling = {}
        else:
            continue
        # A union schema alone cannot prove that a particular service populates a branch.
        verified = not output or len(kinds) == 1 or name in IDENTIFIERS
        role_entities = {
            "linked_data_assets": "data_asset",
            "linked_use_cases": "use_case",
            "linked_business_terms": "business_term",
            "subjects": None,
            "records": None,
            "results": None,
            "nodes": None,
        }
        container = parent.split(".")[-1].removesuffix("[]")
        if output and container in role_entities:
            expected = role_entities[container]
            kinds = (
                [k for k in kinds if ENTITY_ALIASES.get(k, k) == expected]
                if expected
                else kinds
            )
            verified = True
        if (
            output
            and container == "items"
            and tool_name
            in {
                "cde_list_product_quality_gaps",
                "data_product_list_low_quality",
                "data_product_list_quality_gaps",
                "source_system_list_quality_gaps",
                "use_case_list_quality_risks",
            }
        ):
            expected = (
                "critical_data_element"
                if tool_name.startswith("cde_")
                else "data_product"
                if tool_name.startswith("data_product_")
                else "source_system"
                if tool_name.startswith("source_system_")
                else "use_case"
            )
            kinds = [k for k in kinds if k == expected]
            verified = True
        if output and container in ACTIVE_REFERENCE_ROLES.get(tool_name, ()):
            kinds = [
                kind
                for kind in kinds
                if ENTITY_ALIASES.get(kind, kind) == REFERENCE_ROLES[container]
            ]
            verified = True
        if path.startswith("evidence."):
            verified = False
        for kind in kinds:
            canonical = ENTITY_ALIASES.get(kind, kind)
            if canonical not in {
                *SUBJECTS,
                "user",
                "data_use_contract",
                "metric_definition",
                "maturity_indicator",
            }:
                continue
            result.append(
                Identifier(
                    path=path,
                    entity_type=canonical,
                    value_type=node["type"],
                    many="[]" in path,
                    required=node["required_field"],
                    navigation_verified=verified,
                    discriminator=sibling_path if sibling else None,
                    discriminator_value=kind if sibling else None,
                )
            )
    return result


def _subject(
    name: str, accepted: list[Identifier], produced: list[Identifier]
) -> Subject:
    # Subject ownership is distinct from orchestration capability and Domain filtering.
    return cast(Subject, primary_subject(name))


def _authorization(name: str) -> list[str]:
    # These describe existing execution boundaries; they are never permission decisions.
    policy = [
        "The caller must be authenticated and enabled. Agent grants are checked for the requested tool. Resource services recheck access."
    ]
    if name in ISSUE_API_TOOLS:
        return policy + [
            "Independent-agent Issue API policy: live exact tool grant plus data_issue_get_workspace, exact domain and every linked subject/evidence boundary. Writes require confirmation and API version guards. Human assignment/approval, verification decisions, closure/reopening and risk acceptance are excluded. Existing legacy Issue tools/grants remain unchanged."
        ]
    if name in LINEAGE_WRITE_TOOLS:
        return policy + [
            "Independent agents only; live separate write grant, data_asset_get and data_asset_get_lineage, and confirmed=true. Both Assets follow API lineage eligibility: exact effective domain, or unambiguous in-domain effective owner for unassigned Assets only. Saves validate the technical type pair; retraction preserves provider observations. The agent cannot maintain another producer's edge. Current contribution settings apply; legacy graph reads are unchanged."
        ]
    if name in TERM_WORKSPACE_TOOLS:
        return policy + [
            "Independent agents only; live context/workspace and separate operation grants; exact-domain public ordinary Glossary, active current native Term. Writes use API row-version checks; exact content publication also rejects pending relationship/Product proposals. Explicit publish grant is sufficient approval; owner/hierarchy/kind remain fixed."
        ]
    if name in GLOSSARY_WRITE_TOOLS:
        return policy + [
            "Independent agents only; glossary_get_context and the separate write grant, confirmed=true; exact assigned domain, public ordinary Glossaries, API contribution and human-owner validation. First-draft Terms only, no publication or existing Term edits."
        ]
    if name == QUALITY_CHECK_CREATE:
        return policy + [
            "Independent agents only. Live create grant and confirmed=true. The API requires an active or deprecated Asset in the exact effective Data Domain. Retries are scoped to the registering agent, the Asset and the external Check identity. History requires its own grant."
        ]
    if name in API_POLICY_TOOLS:
        return policy + [
            "Independent agents only; live explicit grants. Integration API exact effective-domain write policy or exact-domain responsibility lookup, without Product-membership scope. Asset writes require data_asset_get and confirmed=true; human owner and contribution checks remain enforced."
        ]
    if name in {
        "data_product_publish",
        "data_product_validate_publication",
        "data_product_create_publication_draft",
    }:
        return policy + [
            "Domain publication authority: administrator, Data Domain Owner or Lead Data Steward; agents require exact-domain Lead Data Steward and individual tool grants.",
            "Agent Asset references require active Source Systems in the assigned Data Domain; nomination requires a separate grant and human ownership acknowledgement.",
            "Family/predecessor/version checks run in the shared publication service; confirmation never grants resource authority.",
        ]
    if name in {"data_issue_get", "data_issue_search", "data_issue_find_similar"}:
        return policy + [
            "Human User only; data_issues.service read policy (participants/domain roles/private subjects)."
        ]
    if name in SUPPORTED_PERMISSIONS or name == "data_product_execute_access_request":
        policy.append("Independent agents require individual tool/action grants.")
        policy.append(
            "Caller-owned scope."
            if name in CALLER_READ_TOOLS
            else "Cross-domain catalogue/analytical grant rules; related resources rechecked."
            if name in GLOBAL_READ_TOOLS
            else "Assigned-domain Agent scope; Asset scope applies independently."
        )
    if any(
        word in IMPLEMENTATION_NAMES.get(name, name)
        for word in (
            "maturity",
            "quality",
            "shared_metric",
            "governance_context",
            "contract_coverage",
            "unused_data_products",
            "meaningful_business_value",
            "inactive_asset_owners",
            "inactive_stewards",
        )
    ) and name not in {
        "data_quality_list_checks",
        "data_quality_get_check_history",
        "data_quality_get_asset",
    }:
        policy.append(
            "Checked enterprise maturity capability; independent analytical grant where required by the service."
        )
    return policy


def build_catalog(
    registry: Mapping[str, Tool], allowed_names: set[str] | None = None
) -> list[Capability]:
    """Only actual callable definitions form the catalog; grants filter both ends of every edge."""
    selected = {
        name: tool
        for name, tool in registry.items()
        if allowed_names is None or name in allowed_names
    }
    result: dict[str, Capability] = {}
    incoming: dict[str, list[Identifier]] = {}
    for name, tool in sorted(selected.items()):
        inputs = tool.parameters["properties"]["input"]
        # Tool input refs use the registration's root definitions, not an independent signature.
        inputs = {**inputs, "$defs": tool.parameters.get("$defs", {})}
        accepted = identifiers(inputs)
        # FastMCP strips model titles from wire schemas. Recover identity annotations from
        # the actual response model, while field paths and types still come from registration.
        implementation = getattr(tool, "fn", None)
        response_type = (
            get_type_hints(implementation).get("return")
            if callable(implementation)
            else None
        )
        model_titles = (
            {
                path: node["title"]
                for path, node in fields(response_type.model_json_schema()).items()
                if "title" in node
            }
            if isinstance(response_type, type) and issubclass(response_type, BaseModel)
            else {}
        )
        produced = identifiers(
            tool.output_schema or {},
            tool_name=name,
            output=True,
            model_titles=model_titles,
        )
        incoming[name] = accepted
        output_fields = fields(tool.output_schema or {})
        complete = [
            p
            for p in output_fields
            if p
            and p.split(".")[-1]
            in {
                "complete",
                "completeness",
                "has_more",
                "truncated",
                "next_offset",
                "next_cursor",
                "total",
                "matching_total",
                "related_entities_truncated",
                "business_values_truncated",
                "included",
                "metric_population_complete",
                "content_complete",
            }
        ]
        capabilities = [
            "discovery"
            if "_search" in name
            else "mutation"
            if not tool.annotations or not tool.annotations.read_only_hint
            else "investigation"
        ]
        if any(
            x in name
            for x in ("quality", "maturity", "governance", "coverage", "reuse", "value")
        ):
            capabilities.append("governance_analysis")
        if "ownership" in output_fields or "data_owner_id" in output_fields:
            capabilities.append("effective_ownership")
        if "mapped_assets" in output_fields:
            capabilities.append("explicit_asset_mapping")
        if {"numerator", "denominator"}.issubset(output_fields):
            capabilities.append("authoritative_measurement")
        if "executions" in output_fields or "items[].latest_result" in output_fields:
            capabilities.append("quality_evidence")
        result[name] = Capability(
            name=name,
            action=TOOL_ACTION_EXCEPTIONS.get(name)
            or next(
                part
                for part in name.split("_")
                if part
                in {
                    "search",
                    "get",
                    "list",
                    "analyze",
                    "create",
                    "update",
                    "delete",
                    "execute",
                    "validate",
                }
            ),
            primary_subject=_subject(name, accepted, produced),
            capabilities=capabilities,
            accepted_entity_types=sorted({i.entity_type for i in accepted}),
            produced_entity_types=sorted(
                {i.entity_type for i in produced if i.navigation_verified}
            ),
            required_identifiers=[i for i in accepted if i.required],
            returned_identifiers=produced,
            authorization=_authorization(name),
            access=[
                {"permission": permission, **access_facts(permission)}
                for permission in SUPPORTED_PERMISSIONS
                if permission.partition(".")[0] == name
            ],
            side_effect="read_only"
            if tool.annotations and tool.annotations.read_only_hint
            else "mutating",
            completeness_fields=sorted(complete),
            completeness="Use explicit per-population flags; no flag means completeness is unspecified."
            if complete
            else "Terminal detail or unspecified completeness; do not infer absence.",
        )
        if name == "data_management_get_metric":
            from app.data_management_maturity.metric_catalogue import BY_ID

            result[name].subject_variants = {
                key: SUBJECTS[
                    {"cde": "critical_data_element"}.get(
                        key.split(".")[0], key.split(".")[0]
                    )
                ]
                for key in BY_ID
            }
    for name, entry in result.items():
        for output in entry.returned_identifiers:
            if not output.navigation_verified:
                continue
            for consumer, inputs in incoming.items():
                if result[consumer].side_effect != "read_only":
                    continue
                for target in inputs:
                    if (
                        output.entity_type != target.entity_type
                        or output.value_type != target.value_type
                    ):
                        continue
                    # Nested collection inputs need additional context, not a bare ID. Keep them out.
                    if (
                        "." in target.path
                        or "[]" in target.path
                        and not target.path.endswith("[]")
                    ):
                        continue
                    transform = (
                        "fan_out_wrap_list"
                        if output.many and target.many
                        else "fan_out"
                        if output.many
                        else "wrap_list"
                        if target.many
                        else "identity"
                    )
                    entry.downstream.append(
                        ToolRelationship(
                            producer=name,
                            output_field=output.path,
                            consumer=consumer,
                            input_field=target.path,
                            entity_type=output.entity_type,
                            consumer_identifier_required=target.required,
                            additional_required_inputs=sorted(
                                set(
                                    selected[consumer]
                                    .parameters["properties"]["input"]
                                    .get("required", [])
                                )
                                - {target.path.removesuffix("[]"), target.discriminator}
                            ),
                            transformation=transform,
                            producer_discriminator=output.discriminator,
                            producer_value=output.discriminator_value,
                            consumer_discriminator=target.discriminator,
                            consumer_value=target.discriminator_value,
                        )
                    )
    return list(result.values())


def relationship_guidance(entry: Capability, *, limit: int = 4) -> str:
    """Generate compact, conditional guidance only from schema-validated semantic edges."""
    hints = []
    for edge in sorted(
        entry.downstream,
        key=lambda edge: (
            not edge.consumer_identifier_required,
            edge.consumer_discriminator is not None,
            "domain" in edge.entity_type,
            edge.output_field.count("."),
            edge.consumer,
        ),
    ):
        if edge.consumer == entry.name:
            continue
        guard = (
            f" when {edge.producer_discriminator}={edge.producer_value}"
            if edge.producer_discriminator
            else ""
        )
        selector = (
            f", {edge.consumer_discriminator}={edge.consumer_value}"
            if edge.consumer_discriminator
            else ""
        )
        hint = f"{edge.output_field}{guard} -> {edge.consumer}({edge.input_field}{selector}) [{edge.transformation}]"
        if edge.additional_required_inputs:
            hint += " also requires " + ", ".join(edge.additional_required_inputs)
        if hint not in hints:
            hints.append(hint)
        if len(hints) >= limit:
            break
    return (
        "Validated relationships: "
        + "; ".join(hints)
        + ". Reauthorize downstream; paginate/fan out only when relevant."
        if hints
        else ""
    )


def argument_fragments(edge: ToolRelationship, payload: dict) -> list[dict]:
    """Apply a validated field mapping, returning partial arguments rather than invoking a tool."""
    values = [(payload, payload)]
    for segment in edge.output_field.split("."):
        name = segment.removesuffix("[]")
        next_values = []
        for value, _parent in values:
            if not isinstance(value, dict):
                continue
            child = value.get(name)
            if segment.endswith("[]"):
                next_values.extend((item, value) for item in (child or []))
            elif child is not None:
                next_values.append((child, value))
        values = next_values
    ids = []
    for value, parent in values:
        if (
            edge.producer_discriminator
            and parent.get(edge.producer_discriminator.split(".")[-1])
            != edge.producer_value
        ):
            continue
        if value not in ids:
            ids.append(value)
    key = edge.input_field.removesuffix("[]")
    fragments: list[dict] = (
        [{key: ids}]
        if "wrap_list" in edge.transformation and ids
        else [{key: value} for value in ids]
    )
    if edge.consumer_discriminator:
        for fragment in fragments:
            fragment[edge.consumer_discriminator] = edge.consumer_value
    return fragments


NATIVE_ALIASES = {
    "get_data_issue": "data_issue_get",
    "find_products_without_quality_coverage": "data_product_list_quality_gaps",
    "find_related_entities": "data_management_list_related_entities",
    "show_shared_metric_records": "data_management_get_metric",
}


def native_guidance(
    name: str, available_names: set[str], registry: Mapping[str, Tool]
) -> str:
    """Share subject/capability meaning without pretending native and MCP signatures are equal."""
    if name not in available_names:
        return ""
    public_name = NATIVE_ALIASES.get(name, name)
    if public_name not in registry:
        return ""
    entry = next(
        entry
        for entry in build_catalog(registry, {public_name})
        if entry.name == public_name
    )
    return f"Business subject: {entry.primary_subject}; capabilities: {', '.join(entry.capabilities)}. Metric subject variants follow their versioned definition."


def discovery_metadata(entry: Capability) -> dict:
    """Keep discovery small: structural detail remains in schemas and generated documentation."""
    return {
        **entry.model_dump(mode="json", exclude={"returned_identifiers", "downstream"}),
        "relationship_guidance": relationship_guidance(entry),
    }


def validate_catalog(registry: Mapping[str, Tool], entries: list[Capability]) -> None:
    """Reject stale manually edited/generated metadata against the current authoritative schemas."""
    expected = {entry.name: entry for entry in build_catalog(registry)}
    if len(entries) != len(expected) or {entry.name for entry in entries} != set(
        expected
    ):
        raise ValueError("Catalog registration drift")
    for entry in entries:
        if entry.model_dump() != expected[entry.name].model_dump():
            raise ValueError(f"Catalog schema or semantic drift: {entry.name}")

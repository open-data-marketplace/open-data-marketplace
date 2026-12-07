"""Business-to-logical assertions grounded in the curated operational domain subjects."""

from dataclasses import dataclass

from app.logical_data_models.model import LogicalMappingType
from scripts.reference_domain_architecture import OBJECT_BLUEPRINTS
from scripts.reference_logical_data_models import (
    PHYSICAL_ENTITY_MAPPINGS,
    PhysicalEntityMappingDefinition,
)


@dataclass(frozen=True)
class AttributeLink:
    """Preserve semantic level and distinguish an insured-role subset from general participation."""

    business_key: str
    logical_code: str
    mapping_type: LogicalMappingType = "EXACT"
    physical_mapping_type: LogicalMappingType = "EXACT"


@dataclass(frozen=True)
class VerticalLink:
    """Keep each business interpretation within its explicit Entity and Source System context."""

    domain_key: str
    object_key: str
    model_code: str
    entity_code: str
    attributes: tuple[AttributeLink, ...]
    implementations: tuple[PhysicalEntityMappingDefinition, ...]
    mapping_type: LogicalMappingType = "EXACT"
    rationale: str = ""


# Shared model containers do not broaden a domain's implementation scope.
VERTICAL_LINKS = tuple(
    VerticalLink(
        blueprint.domain_key,
        blueprint.object_key,
        blueprint.model_code,
        blueprint.entity_code,
        tuple(
            AttributeLink(
                binding.business_key,
                binding.logical_code,
                "PARTIAL"
                if (blueprint.model_code, blueprint.entity_code, binding.logical_code)
                == ("POLICY_CONTRACT_LDM", "INSURED_PARTY", "INSURED_ROLE_CODE")
                else "EXACT",
            )
            for binding in blueprint.attributes
        ),
        tuple(
            mapping
            for mapping in PHYSICAL_ENTITY_MAPPINGS
            if (mapping.model_code, mapping.entity_code, mapping.domain_key)
            == (
                blueprint.model_code,
                blueprint.entity_code,
                blueprint.domain_key,
            )
        ),
        blueprint.mapping_type,
        f"The {blueprint.domain_key} operational subject implements the explicitly selected {blueprint.entity_code} scope; {blueprint.mapping_type.lower()} preserves the distinction from the shared or broader concept."
        if blueprint.mapping_type != "EXACT"
        else "",
    )
    for blueprint in OBJECT_BLUEPRINTS
)

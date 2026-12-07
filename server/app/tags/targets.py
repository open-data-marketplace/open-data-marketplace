"""Map the supported vocabulary to existing catalogue identities and read scope."""

from sqlalchemy import Select, select

from app.assets.model import Asset
from app.business_terms.models.term import BusinessTerm
from app.critical_data_elements.model import CriticalDataElement
from app.critical_data_elements.repository import visible as visible_cdes
from app.data_products.model import DataProduct
from app.glossaries.model import Glossary
from app.glossaries.repository import restrict_to_visible
from app.tags.entity_types import TagEntityType
from app.use_cases.model import UseCase
from app.users.model import User

TagTarget = (
    Asset | BusinessTerm | DataProduct | Glossary | UseCase | CriticalDataElement
)
TARGET_MODELS: dict[
    TagEntityType,
    type[Asset]
    | type[BusinessTerm]
    | type[DataProduct]
    | type[Glossary]
    | type[UseCase]
    | type[CriticalDataElement],
] = {
    TagEntityType.BUSINESS_TERM: BusinessTerm,
    TagEntityType.GLOSSARY: Glossary,
    TagEntityType.USE_CASE: UseCase,
    TagEntityType.DATA_PRODUCT: DataProduct,
    TagEntityType.DATA_ASSET: Asset,
    TagEntityType.CRITICAL_DATA_ELEMENT: CriticalDataElement,
}


def visible_targets(
    entity_type: TagEntityType, actor: User, *, include_archived: bool = True
) -> Select:
    # Reuse SQL glossary visibility for both direct reads and reverse lookup counts.
    model = TARGET_MODELS[entity_type]
    # Governance owns CDE read scope, including private Business Term visibility.
    if entity_type == TagEntityType.CRITICAL_DATA_ELEMENT:
        statement = visible_cdes(actor).with_only_columns(CriticalDataElement.id)
        return (
            statement
            if include_archived
            else statement.where(BusinessTerm.archived.is_(False))
        )
    statement = select(model.id)
    if entity_type == TagEntityType.BUSINESS_TERM:
        statement = restrict_to_visible(
            statement.join(Glossary, Glossary.id == BusinessTerm.glossary_id), actor
        )
    elif entity_type == TagEntityType.GLOSSARY:
        statement = restrict_to_visible(statement, actor)
    # Historical detail reads retain assignments; reverse discovery follows the Search Results lifecycle rules.
    if not include_archived:
        if entity_type == TagEntityType.DATA_ASSET:
            statement = statement.where(Asset.status != "archived")
        elif entity_type == TagEntityType.BUSINESS_TERM:
            statement = statement.where(BusinessTerm.archived.is_(False))
    return statement

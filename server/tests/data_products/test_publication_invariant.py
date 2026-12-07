"""Every adapter uses the same Marketplace publication and lifecycle contract."""

from copy import deepcopy
from typing import get_args
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.agent.tools import NativePublishInput
from app.data_products.model import DataProduct
from app.data_products.publication_schemas import PublishRequest
from app.data_products.schemas import DataProductUpdate, DataProductWrite
from app.data_products.status import DataProductStatus, require_status_transition

FIELDS = {
    "name": "Customer data",
    "definition": "Customer records for governed reuse.",
    "type": "subject-oriented",
    "update_frequency": "daily",
    "data_product_owner_id": 1,
    "domain_id": 1,
    "certification_status": False,
}


def test_programmatic_creation_defaults_to_published():
    assert DataProductWrite.model_validate(FIELDS).status == "published"


def test_update_omitted_status_is_not_a_publication_instruction():
    update = DataProductUpdate.model_validate(deepcopy(FIELDS))
    assert "status" not in update.model_fields_set
    assert "status" not in update.model_dump(exclude_unset=True)


@pytest.mark.parametrize("model", [PublishRequest, NativePublishInput])
@pytest.mark.parametrize("status", ["published", "build", "retired"])
def test_programmatic_publication_rejects_status_input(model, status):
    # Publication is an operation, never a caller-selected Marketplace lifecycle.
    with pytest.raises(ValidationError):
        model(declaration={}, confirmed=True, status=status)


@pytest.mark.parametrize("model", [PublishRequest, NativePublishInput])
def test_declaration_adapters_default_to_published_and_do_not_bypass_proposals(model):
    request = model(declaration="{}", confirmed=True)
    assert request.status == "published"
    with pytest.raises(ValidationError):
        model(declaration="{}", confirmed=True, status="build")


@pytest.mark.parametrize("start", get_args(DataProductStatus))
@pytest.mark.parametrize("target", get_args(DataProductStatus))
def test_explicit_lifecycle_matrix(start, target):
    product = DataProduct(id=1, family_id=1, status=start)
    db = MagicMock()
    db.scalar.return_value = None
    allowed = {
        "ideation": {
            "ideation",
            "design",
            "build",
            "published",
            "contained",
            "retired",
        },
        "design": {"ideation", "design", "build", "published", "contained", "retired"},
        "build": {"ideation", "design", "build", "published", "contained", "retired"},
        "published": {"published", "contained", "retired"},
        "contained": {"contained", "retired"},
        "retired": {"retired"},
    }
    if target in allowed[start]:
        require_status_transition(product, target, db)
    else:
        with pytest.raises(HTTPException) as error:
            require_status_transition(product, target, db)
        assert error.value.status_code == 409


def test_persisted_release_history_blocks_a_downgrade_even_without_current_pointer():
    product = DataProduct(id=1, family_id=1, status="build")
    db = MagicMock()
    db.scalar.return_value = 7
    with pytest.raises(HTTPException) as error:
        require_status_transition(product, "ideation", db)
    assert error.value.status_code == 409


def test_partial_updates_preserve_omissions_and_reject_explicit_null():
    update = DataProductUpdate(icon="chart")
    assert update.model_dump(exclude_unset=True) == {"icon": "chart"}
    with pytest.raises(ValidationError):
        DataProductUpdate(status=None)


@pytest.mark.parametrize("status", ["published", "ideation", "build", "retired"])
def test_standard_programmatic_models_have_no_lifecycle_selector(status):
    # Working UI states cannot leak into the ordinary REST integration contract.
    from app.data_products.schemas import DataProductApiCreate, DataProductApiUpdate

    with pytest.raises(ValidationError):
        DataProductApiCreate.model_validate({**FIELDS, "status": status})
    with pytest.raises(ValidationError):
        DataProductApiUpdate.model_validate({"status": status})
    assert "status" not in DataProductApiCreate.model_json_schema()["properties"]
    assert DataProductApiUpdate(name="Clarified name").model_dump(
        exclude_unset=True
    ) == {"name": "Clarified name"}

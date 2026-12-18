"""Initial consumer evidence includes its effective projection before any owner edit."""

from unittest.mock import Mock

import pytest
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.data_use_contracts import generation
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.data_use_contracts.odcs_extension import (
    SCOPE_PROPERTY,
    ContractScope,
    custom_value,
    effective_access,
)
from app.data_use_contracts.odcs_validation import PinnedODCSValidator
from app.data_use_contracts.requested_scope import RequestedTable
from app.source_systems.model import SourceSystem


def test_initial_document_includes_effective_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Isolate catalogue reads while exercising real generation, serialization and official validation.
    source = SourceSystem(
        id=7, code="test-source", name="Test source", source_type="mysql"
    )
    table = Asset(
        id=20,
        name="customer",
        asset_type=AssetType(code="table"),
        source_system=source,
        source_system_id=source.id,
        external_qualified_name="mysql://test-source/catalog/customer",
    )
    columns = tuple(
        Asset(
            id=identity,
            name=f"column_{identity}",
            metadata_json={"native_type": "BIGINT", "nullable": False},
            asset_type=AssetType(code="column"),
            source_system_id=source.id,
            external_qualified_name=f"mysql://test-source/catalog/customer/column_{identity}",
        )
        for identity in (31, 30)
    )
    contract = DataUseContract(
        id=42,
        use_case_activity_id=21,
        purpose="Consumer analysis",
        justification="Reviewed request",
        data_products=[DataUseContractDataProduct(data_product_id=10)],
    )
    monkeypatch.setattr(generation, "product_formats", lambda *_: set())
    monkeypatch.setattr(
        generation,
        "requested_tables",
        lambda *_: [RequestedTable(data_product_id=10, table=table, columns=columns)],
    )
    monkeypatch.setattr(
        generation,
        "effective_codes",
        lambda *_: {20: "INTERNAL", 30: "INTERNAL", 31: "INTERNAL"},
    )
    # Without typed rows the generator must use the stored physical metadata.
    monkeypatch.setattr(generation, "load_column_attributes", lambda *_: {})
    proposal = generation.generate_initial_document(Mock(spec=Session), contract)
    scope = ContractScope.model_validate(
        custom_value(proposal.odcs_document, SCOPE_PROPERTY)
    )
    assert scope.effective_access == effective_access(proposal.policies)
    assert scope.effective_access is not None
    assert scope.effective_access[0].column_asset_ids == [30, 31]
    assert PinnedODCSValidator().validate(proposal.odcs_document, "v3.2.0") == []

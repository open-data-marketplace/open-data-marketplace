"""Published source rules expose their direct connected group without inferring team ownership."""

import pytest
from fastapi import HTTPException

from app.source_systems.filter_group_model import FilterGroup
from app.source_systems.scan_router import published_source_rules
from tests.source_systems.test_filter_groups_mysql import delegation as delegation
from tests.source_systems.test_filter_groups_mysql import mapping_key, parent_settings
from tests.source_systems.test_scan_policy_mysql import draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def test_published_rule_has_direct_group_connection(delegation, world):
    # A newer draft does not change the source rule or its stable group relationship.
    db, _, admin, source, domains, _, outsider, _, group_id, _ = delegation
    group = db.get_one(FilterGroup, group_id)
    draft(world, parent_settings(mapping_key(db, source, group), domains[0].id))
    result = published_source_rules(source.id, db, admin)
    assert len(result.rules) == 2
    assert result.rules[0].filter_groups[0].id == group_id
    assert result.rules[1].filter_groups[0].id == group_id
    assert result.rules[1].domain_name == domains[0].name
    assert result.rules[0].logical_key == mapping_key(
        db, source, db.get_one(FilterGroup, group_id)
    )
    with pytest.raises(HTTPException) as denied:
        published_source_rules(source.id, db, outsider)
    assert denied.value.status_code == 403

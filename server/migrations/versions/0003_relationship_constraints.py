"""Attach all cross-feature and cyclic catalogue relationships."""

from alembic import op

from migrations.baseline import execute, require_empty_business_data

revision = "pg_0003_relationship_constraints"
down_revision = "pg_0002_catalogue_schema"
branch_labels = None
depends_on = None

FOREIGN_KEYS = (
    (
        "access_request_review",
        "access_request_review_ibfk_2",
        r"""ALTER TABLE access_request_review ADD CONSTRAINT "access_request_review_ibfk_2" FOREIGN KEY (contract_id) REFERENCES data_use_contract(id) ON DELETE SET NULL""",
    ),
    (
        "agent_conversation",
        "agent_conversation_ibfk_1",
        r"""ALTER TABLE agent_conversation ADD CONSTRAINT "agent_conversation_ibfk_1" FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "agent_message",
        "agent_message_ibfk_1",
        r"""ALTER TABLE agent_message ADD CONSTRAINT "agent_message_ibfk_1" FOREIGN KEY (conversation_id) REFERENCES agent_conversation(id) ON DELETE CASCADE""",
    ),
    (
        "ai_mapping_analysis",
        "ai_mapping_analysis_ibfk_1",
        r"""ALTER TABLE ai_mapping_analysis ADD CONSTRAINT "ai_mapping_analysis_ibfk_1" FOREIGN KEY (requester_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "ai_mapping_analysis",
        "ai_mapping_analysis_ibfk_2",
        r"""ALTER TABLE ai_mapping_analysis ADD CONSTRAINT "ai_mapping_analysis_ibfk_2" FOREIGN KEY (glossary_id) REFERENCES glossary(id) ON DELETE RESTRICT""",
    ),
    (
        "ai_mapping_analysis",
        "ai_mapping_analysis_ibfk_3",
        r"""ALTER TABLE ai_mapping_analysis ADD CONSTRAINT "ai_mapping_analysis_ibfk_3" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "ai_mapping_suggestion",
        "ai_mapping_suggestion_ibfk_1",
        r"""ALTER TABLE ai_mapping_suggestion ADD CONSTRAINT "ai_mapping_suggestion_ibfk_1" FOREIGN KEY (analysis_id) REFERENCES ai_mapping_analysis(id) ON DELETE CASCADE""",
    ),
    (
        "ai_mapping_suggestion",
        "ai_mapping_suggestion_ibfk_2",
        r"""ALTER TABLE ai_mapping_suggestion ADD CONSTRAINT "ai_mapping_suggestion_ibfk_2" FOREIGN KEY (glossary_id) REFERENCES glossary(id) ON DELETE RESTRICT""",
    ),
    (
        "ai_mapping_suggestion",
        "ai_mapping_suggestion_ibfk_3",
        r"""ALTER TABLE ai_mapping_suggestion ADD CONSTRAINT "ai_mapping_suggestion_ibfk_3" FOREIGN KEY (business_term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "ai_mapping_suggestion",
        "ai_mapping_suggestion_ibfk_4",
        r"""ALTER TABLE ai_mapping_suggestion ADD CONSTRAINT "ai_mapping_suggestion_ibfk_4" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "ai_mapping_suggestion",
        "ai_mapping_suggestion_ibfk_5",
        r"""ALTER TABLE ai_mapping_suggestion ADD CONSTRAINT "ai_mapping_suggestion_ibfk_5" FOREIGN KEY (reviewer_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "application_catalog_scan_request",
        "application_catalog_scan_request_ibfk_1",
        r"""ALTER TABLE application_catalog_scan_request ADD CONSTRAINT "application_catalog_scan_request_ibfk_1" FOREIGN KEY (application_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "application_catalog_scan_request",
        "application_catalog_scan_request_ibfk_2",
        r"""ALTER TABLE application_catalog_scan_request ADD CONSTRAINT "application_catalog_scan_request_ibfk_2" FOREIGN KEY (run_id) REFERENCES source_system_sync_run(id) ON DELETE SET NULL""",
    ),
    (
        "application_product_creation",
        "application_product_creation_ibfk_1",
        r"""ALTER TABLE application_product_creation ADD CONSTRAINT "application_product_creation_ibfk_1" FOREIGN KEY (application_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "application_product_creation",
        "application_product_creation_ibfk_2",
        r"""ALTER TABLE application_product_creation ADD CONSTRAINT "application_product_creation_ibfk_2" FOREIGN KEY (data_product_id) REFERENCES data_product(id) ON DELETE SET NULL""",
    ),
    (
        "assistant_investigation_evidence",
        "assistant_investigation_evidence_ibfk_1",
        r"""ALTER TABLE assistant_investigation_evidence ADD CONSTRAINT "assistant_investigation_evidence_ibfk_1" FOREIGN KEY (investigation_id) REFERENCES assistant_investigation(id) ON DELETE CASCADE""",
    ),
    (
        "assistant_investigation_evidence",
        "assistant_investigation_evidence_ibfk_2",
        r"""ALTER TABLE assistant_investigation_evidence ADD CONSTRAINT "assistant_investigation_evidence_ibfk_2" FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "assistant_investigation_finding_set",
        "assistant_investigation_finding_set_ibfk_1",
        r"""ALTER TABLE assistant_investigation_finding_set ADD CONSTRAINT "assistant_investigation_finding_set_ibfk_1" FOREIGN KEY (investigation_id) REFERENCES assistant_investigation(id) ON DELETE CASCADE""",
    ),
    (
        "assistant_investigation_finding_set",
        "assistant_investigation_finding_set_ibfk_2",
        r"""ALTER TABLE assistant_investigation_finding_set ADD CONSTRAINT "assistant_investigation_finding_set_ibfk_2" FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "assistant_investigation",
        "assistant_investigation_ibfk_1",
        r"""ALTER TABLE assistant_investigation ADD CONSTRAINT "assistant_investigation_ibfk_1" FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "collection_mapping_analysis",
        "collection_mapping_analysis_ibfk_1",
        r"""ALTER TABLE collection_mapping_analysis ADD CONSTRAINT "collection_mapping_analysis_ibfk_1" FOREIGN KEY (requester_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "collection_mapping_analysis",
        "collection_mapping_analysis_ibfk_2",
        r"""ALTER TABLE collection_mapping_analysis ADD CONSTRAINT "collection_mapping_analysis_ibfk_2" FOREIGN KEY (glossary_id) REFERENCES glossary(id) ON DELETE RESTRICT""",
    ),
    (
        "collection_mapping_analysis",
        "collection_mapping_analysis_ibfk_3",
        r"""ALTER TABLE collection_mapping_analysis ADD CONSTRAINT "collection_mapping_analysis_ibfk_3" FOREIGN KEY (logical_model_id) REFERENCES logical_data_model(id) ON DELETE RESTRICT""",
    ),
    (
        "collection_mapping_suggestion",
        "collection_mapping_suggestion_ibfk_1",
        r"""ALTER TABLE collection_mapping_suggestion ADD CONSTRAINT "collection_mapping_suggestion_ibfk_1" FOREIGN KEY (analysis_id) REFERENCES collection_mapping_analysis(id) ON DELETE CASCADE""",
    ),
    (
        "collection_mapping_suggestion",
        "collection_mapping_suggestion_ibfk_2",
        r"""ALTER TABLE collection_mapping_suggestion ADD CONSTRAINT "collection_mapping_suggestion_ibfk_2" FOREIGN KEY (glossary_id) REFERENCES glossary(id) ON DELETE RESTRICT""",
    ),
    (
        "collection_mapping_suggestion",
        "collection_mapping_suggestion_ibfk_3",
        r"""ALTER TABLE collection_mapping_suggestion ADD CONSTRAINT "collection_mapping_suggestion_ibfk_3" FOREIGN KEY (business_term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "collection_mapping_suggestion",
        "collection_mapping_suggestion_ibfk_4",
        r"""ALTER TABLE collection_mapping_suggestion ADD CONSTRAINT "collection_mapping_suggestion_ibfk_4" FOREIGN KEY (logical_entity_id) REFERENCES logical_entity(id) ON DELETE RESTRICT""",
    ),
    (
        "collection_mapping_suggestion",
        "collection_mapping_suggestion_ibfk_5",
        r"""ALTER TABLE collection_mapping_suggestion ADD CONSTRAINT "collection_mapping_suggestion_ibfk_5" FOREIGN KEY (logical_attribute_id) REFERENCES logical_attribute(id) ON DELETE RESTRICT""",
    ),
    (
        "collection_mapping_suggestion",
        "collection_mapping_suggestion_ibfk_6",
        r"""ALTER TABLE collection_mapping_suggestion ADD CONSTRAINT "collection_mapping_suggestion_ibfk_6" FOREIGN KEY (reviewer_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_favorite",
        "data_product_favorite_ibfk_1",
        r"""ALTER TABLE data_product_favorite ADD CONSTRAINT "data_product_favorite_ibfk_1" FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "data_product_favorite",
        "data_product_favorite_ibfk_2",
        r"""ALTER TABLE data_product_favorite ADD CONSTRAINT "data_product_favorite_ibfk_2" FOREIGN KEY (data_product_id) REFERENCES data_product(id) ON DELETE CASCADE""",
    ),
    (
        "data_product_release",
        "data_product_release_ibfk_1",
        r"""ALTER TABLE data_product_release ADD CONSTRAINT "data_product_release_ibfk_1" FOREIGN KEY (actor_user_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_release",
        "data_product_release_ibfk_2",
        r"""ALTER TABLE data_product_release ADD CONSTRAINT "data_product_release_ibfk_2" FOREIGN KEY (actor_agent_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_review",
        "data_product_review_data_product_id_fkey",
        r"""ALTER TABLE data_product_review ADD CONSTRAINT data_product_review_data_product_id_fkey FOREIGN KEY (data_product_id) REFERENCES data_product(id) ON DELETE CASCADE""",
    ),
    (
        "domain_feature_scope",
        "domain_feature_scope_domain_id_fkey",
        r"""ALTER TABLE domain_feature_scope ADD CONSTRAINT "domain_feature_scope_domain_id_fkey" FOREIGN KEY (domain_id) REFERENCES domain(id) ON DELETE CASCADE""",
    ),
    (
        "domain_feature_scope",
        "domain_feature_scope_updated_by_user_id_fkey",
        r"""ALTER TABLE domain_feature_scope ADD CONSTRAINT "domain_feature_scope_updated_by_user_id_fkey" FOREIGN KEY (updated_by_user_id) REFERENCES users(id) ON DELETE SET NULL""",
    ),
    (
        "external_agent",
        "external_agent_ibfk_1",
        r"""ALTER TABLE external_agent ADD CONSTRAINT "external_agent_ibfk_1" FOREIGN KEY (domain_id) REFERENCES domain(id) ON DELETE SET NULL""",
    ),
    (
        "external_agent",
        "external_agent_ibfk_2",
        r"""ALTER TABLE external_agent ADD CONSTRAINT "external_agent_ibfk_2" FOREIGN KEY (created_by_id) REFERENCES users(id) ON DELETE SET NULL""",
    ),
    (
        "external_agent_token",
        "external_agent_token_ibfk_1",
        r"""ALTER TABLE external_agent_token ADD CONSTRAINT "external_agent_token_ibfk_1" FOREIGN KEY (created_by_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "access_request_review",
        "fk_access_review_agent",
        r"""ALTER TABLE access_request_review ADD CONSTRAINT "fk_access_review_agent" FOREIGN KEY (requester_agent_id) REFERENCES external_agent(id) ON DELETE CASCADE""",
    ),
    (
        "access_request_review",
        "fk_access_review_user",
        r"""ALTER TABLE access_request_review ADD CONSTRAINT "fk_access_review_user" FOREIGN KEY (requester_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "application_domain",
        "fk_application_domain_owner",
        r"""ALTER TABLE application_domain ADD CONSTRAINT "fk_application_domain_owner" FOREIGN KEY (application_domain_owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "application_domain",
        "fk_application_domain_parent",
        r"""ALTER TABLE application_domain ADD CONSTRAINT "fk_application_domain_parent" FOREIGN KEY (parent_application_domain_id) REFERENCES application_domain(id) ON DELETE RESTRICT""",
    ),
    (
        "asset",
        "fk_asset_asset_type",
        r"""ALTER TABLE asset ADD CONSTRAINT "fk_asset_asset_type" FOREIGN KEY (asset_type_id) REFERENCES asset_type(id) ON DELETE RESTRICT""",
    ),
    (
        "asset",
        "fk_asset_assignment_policy",
        r"""ALTER TABLE asset ADD CONSTRAINT "fk_asset_assignment_policy" FOREIGN KEY (assignment_policy_id, source_system_id) REFERENCES source_scan_policy(id, source_system_id) ON DELETE RESTRICT""",
    ),
    (
        "asset",
        "fk_asset_assignment_rule",
        r"""ALTER TABLE asset ADD CONSTRAINT "fk_asset_assignment_rule" FOREIGN KEY (assignment_rule_id, assignment_policy_id, source_system_id) REFERENCES source_scan_domain_rule(id, policy_id, source_system_id) ON DELETE RESTRICT""",
    ),
    (
        "asset_attribute_type",
        "fk_asset_attribute_type_asset_type",
        r"""ALTER TABLE asset_attribute_type ADD CONSTRAINT "fk_asset_attribute_type_asset_type" FOREIGN KEY (asset_type_id) REFERENCES asset_type(id) ON DELETE RESTRICT""",
    ),
    (
        "asset_attribute_value",
        "fk_asset_attribute_value_asset",
        r"""ALTER TABLE asset_attribute_value ADD CONSTRAINT "fk_asset_attribute_value_asset" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE CASCADE""",
    ),
    (
        "asset_attribute_value",
        "fk_asset_attribute_value_asset_type",
        r"""ALTER TABLE asset_attribute_value ADD CONSTRAINT "fk_asset_attribute_value_asset_type" FOREIGN KEY (asset_id, asset_type_id) REFERENCES asset(id, asset_type_id) ON DELETE CASCADE""",
    ),
    (
        "asset_attribute_value",
        "fk_asset_attribute_value_attribute_type",
        r"""ALTER TABLE asset_attribute_value ADD CONSTRAINT "fk_asset_attribute_value_attribute_type" FOREIGN KEY (attribute_type_id) REFERENCES asset_attribute_type(id) ON DELETE RESTRICT""",
    ),
    (
        "asset_attribute_value",
        "fk_asset_attribute_value_definition",
        r"""ALTER TABLE asset_attribute_value ADD CONSTRAINT "fk_asset_attribute_value_definition" FOREIGN KEY (attribute_type_id, asset_type_id, data_type) REFERENCES asset_attribute_type(id, asset_type_id, data_type) ON DELETE RESTRICT""",
    ),
    (
        "asset",
        "fk_asset_data_domain",
        r"""ALTER TABLE asset ADD CONSTRAINT "fk_asset_data_domain" FOREIGN KEY (data_domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "asset",
        "fk_asset_data_owner",
        r"""ALTER TABLE asset ADD CONSTRAINT "fk_asset_data_owner" FOREIGN KEY (data_owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "asset",
        "fk_asset_discovery_container",
        r"""ALTER TABLE asset ADD CONSTRAINT "fk_asset_discovery_container" FOREIGN KEY (discovery_container_id, source_system_id) REFERENCES source_discovered_container(id, source_system_id) ON DELETE RESTRICT""",
    ),
    (
        "asset",
        "fk_asset_effective_domain",
        r"""ALTER TABLE asset ADD CONSTRAINT "fk_asset_effective_domain" FOREIGN KEY (effective_data_domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "asset",
        "fk_asset_filter_group",
        r"""ALTER TABLE asset ADD CONSTRAINT "fk_asset_filter_group" FOREIGN KEY (filter_group_id, source_system_id) REFERENCES source_filter_group(id, source_system_id)""",
    ),
    (
        "asset",
        "fk_asset_filter_group_policy",
        r"""ALTER TABLE asset ADD CONSTRAINT "fk_asset_filter_group_policy" FOREIGN KEY (filter_group_policy_id, filter_group_id, source_system_id) REFERENCES source_filter_group_policy(id, group_id, source_system_id)""",
    ),
    (
        "asset_history",
        "fk_asset_history_asset",
        r"""ALTER TABLE asset_history ADD CONSTRAINT "fk_asset_history_asset" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "asset",
        "fk_asset_product_family",
        r"""ALTER TABLE asset ADD CONSTRAINT "fk_asset_product_family" FOREIGN KEY (product_family_id) REFERENCES data_product_family(id) ON DELETE RESTRICT""",
    ),
    (
        "asset_relationship",
        "fk_asset_relationship_source",
        r"""ALTER TABLE asset_relationship ADD CONSTRAINT "fk_asset_relationship_source" FOREIGN KEY (source_asset_id) REFERENCES asset(id) ON DELETE CASCADE""",
    ),
    (
        "asset_relationship",
        "fk_asset_relationship_target",
        r"""ALTER TABLE asset_relationship ADD CONSTRAINT "fk_asset_relationship_target" FOREIGN KEY (target_asset_id) REFERENCES asset(id) ON DELETE CASCADE""",
    ),
    (
        "asset_relationship",
        "fk_asset_relationship_type",
        r"""ALTER TABLE asset_relationship ADD CONSTRAINT "fk_asset_relationship_type" FOREIGN KEY (relationship_type_id) REFERENCES asset_relationship_type(id) ON DELETE RESTRICT""",
    ),
    (
        "asset_relationship_type_constraint",
        "fk_asset_relationship_type_constraint_source",
        r"""ALTER TABLE asset_relationship_type_constraint ADD CONSTRAINT "fk_asset_relationship_type_constraint_source" FOREIGN KEY (source_asset_type_id) REFERENCES asset_type(id) ON DELETE RESTRICT""",
    ),
    (
        "asset_relationship_type_constraint",
        "fk_asset_relationship_type_constraint_target",
        r"""ALTER TABLE asset_relationship_type_constraint ADD CONSTRAINT "fk_asset_relationship_type_constraint_target" FOREIGN KEY (target_asset_type_id) REFERENCES asset_type(id) ON DELETE RESTRICT""",
    ),
    (
        "asset_relationship_type_constraint",
        "fk_asset_relationship_type_constraint_type",
        r"""ALTER TABLE asset_relationship_type_constraint ADD CONSTRAINT "fk_asset_relationship_type_constraint_type" FOREIGN KEY (relationship_type_id) REFERENCES asset_relationship_type(id) ON DELETE CASCADE""",
    ),
    (
        "asset",
        "fk_asset_source_system",
        r"""ALTER TABLE asset ADD CONSTRAINT "fk_asset_source_system" FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE RESTRICT""",
    ),
    (
        "audit_record_subject",
        "fk_audit_record_subject_audit_record",
        r"""ALTER TABLE audit_record_subject ADD CONSTRAINT "fk_audit_record_subject_audit_record" FOREIGN KEY (audit_record_id) REFERENCES audit_record(id) ON DELETE CASCADE""",
    ),
    (
        "business_attribute_logical_attribute_mapping",
        "fk_business_attribute_logical_attribute_attribute",
        r"""ALTER TABLE business_attribute_logical_attribute_mapping ADD CONSTRAINT "fk_business_attribute_logical_attribute_attribute" FOREIGN KEY (logical_attribute_id) REFERENCES logical_attribute(id) ON DELETE RESTRICT""",
    ),
    (
        "business_attribute_logical_attribute_mapping",
        "fk_business_attribute_logical_attribute_term",
        r"""ALTER TABLE business_attribute_logical_attribute_mapping ADD CONSTRAINT "fk_business_attribute_logical_attribute_term" FOREIGN KEY (business_term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "business_object_logical_entity_mapping",
        "fk_business_object_logical_entity_entity",
        r"""ALTER TABLE business_object_logical_entity_mapping ADD CONSTRAINT "fk_business_object_logical_entity_entity" FOREIGN KEY (logical_entity_id) REFERENCES logical_entity(id) ON DELETE RESTRICT""",
    ),
    (
        "business_object_logical_entity_mapping",
        "fk_business_object_logical_entity_term",
        r"""ALTER TABLE business_object_logical_entity_mapping ADD CONSTRAINT "fk_business_object_logical_entity_term" FOREIGN KEY (business_term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "business_rule",
        "fk_business_rule_creator",
        r"""ALTER TABLE business_rule ADD CONSTRAINT "fk_business_rule_creator" FOREIGN KEY (created_by_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "business_rule_data_quality_check",
        "fk_business_rule_data_quality_check_check",
        r"""ALTER TABLE business_rule_data_quality_check ADD CONSTRAINT "fk_business_rule_data_quality_check_check" FOREIGN KEY (data_quality_check_id) REFERENCES data_quality_check(id) ON DELETE RESTRICT""",
    ),
    (
        "business_rule_data_quality_check",
        "fk_business_rule_data_quality_check_rule",
        r"""ALTER TABLE business_rule_data_quality_check ADD CONSTRAINT "fk_business_rule_data_quality_check_rule" FOREIGN KEY (business_rule_id) REFERENCES business_rule(id) ON DELETE RESTRICT""",
    ),
    (
        "business_rule",
        "fk_business_rule_domain",
        r"""ALTER TABLE business_rule ADD CONSTRAINT "fk_business_rule_domain" FOREIGN KEY (data_domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "business_rule_logical_attribute",
        "fk_business_rule_logical_attribute_attribute",
        r"""ALTER TABLE business_rule_logical_attribute ADD CONSTRAINT "fk_business_rule_logical_attribute_attribute" FOREIGN KEY (logical_attribute_id) REFERENCES logical_attribute(id) ON DELETE RESTRICT""",
    ),
    (
        "business_rule_logical_attribute",
        "fk_business_rule_logical_attribute_rule",
        r"""ALTER TABLE business_rule_logical_attribute ADD CONSTRAINT "fk_business_rule_logical_attribute_rule" FOREIGN KEY (business_rule_id) REFERENCES business_rule(id) ON DELETE RESTRICT""",
    ),
    (
        "business_rule_logical_entity",
        "fk_business_rule_logical_entity_entity",
        r"""ALTER TABLE business_rule_logical_entity ADD CONSTRAINT "fk_business_rule_logical_entity_entity" FOREIGN KEY (logical_entity_id) REFERENCES logical_entity(id) ON DELETE RESTRICT""",
    ),
    (
        "business_rule_logical_entity",
        "fk_business_rule_logical_entity_rule",
        r"""ALTER TABLE business_rule_logical_entity ADD CONSTRAINT "fk_business_rule_logical_entity_rule" FOREIGN KEY (business_rule_id) REFERENCES business_rule(id) ON DELETE RESTRICT""",
    ),
    (
        "business_rule",
        "fk_business_rule_owner",
        r"""ALTER TABLE business_rule ADD CONSTRAINT "fk_business_rule_owner" FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "business_rule",
        "fk_business_rule_previous_version",
        r"""ALTER TABLE business_rule ADD CONSTRAINT "fk_business_rule_previous_version" FOREIGN KEY (previous_version_id) REFERENCES business_rule(id) ON DELETE RESTRICT""",
    ),
    (
        "business_rule",
        "fk_business_rule_steward",
        r"""ALTER TABLE business_rule ADD CONSTRAINT "fk_business_rule_steward" FOREIGN KEY (steward_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term",
        "fk_business_term_glossary",
        r"""ALTER TABLE business_term ADD CONSTRAINT "fk_business_term_glossary" FOREIGN KEY (glossary_id) REFERENCES glossary(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term",
        "fk_business_term_owner",
        r"""ALTER TABLE business_term ADD CONSTRAINT "fk_business_term_owner" FOREIGN KEY (business_term_owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term",
        "fk_business_term_parent",
        r"""ALTER TABLE business_term ADD CONSTRAINT "fk_business_term_parent" FOREIGN KEY (parent_id) REFERENCES business_term(id) ON DELETE SET NULL""",
    ),
    (
        "business_term",
        "fk_business_term_published_revision",
        r"""ALTER TABLE business_term ADD CONSTRAINT "fk_business_term_published_revision" FOREIGN KEY (id, published_revision_id) REFERENCES business_term_revision(business_term_id, id) ON DELETE RESTRICT""",
    ),
    (
        "business_term",
        "fk_business_term_referenced_concept",
        r"""ALTER TABLE business_term ADD CONSTRAINT "fk_business_term_referenced_concept" FOREIGN KEY (referenced_business_concept_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term",
        "fk_business_term_working_revision",
        r"""ALTER TABLE business_term ADD CONSTRAINT "fk_business_term_working_revision" FOREIGN KEY (id, working_revision_id) REFERENCES business_term_revision(business_term_id, id) ON DELETE RESTRICT""",
    ),
    (
        "business_value",
        "fk_business_value_use_case",
        r"""ALTER TABLE business_value ADD CONSTRAINT "fk_business_value_use_case" FOREIGN KEY (use_case_id) REFERENCES use_case(id) ON DELETE CASCADE""",
    ),
    (
        "source_catalog_editor_draft",
        "fk_catalog_editor_policy",
        r"""ALTER TABLE source_catalog_editor_draft ADD CONSTRAINT "fk_catalog_editor_policy" FOREIGN KEY (policy_id, source_system_id) REFERENCES source_scan_policy(id, source_system_id) ON DELETE CASCADE""",
    ),
    (
        "source_catalog_mutation_receipt",
        "fk_catalog_receipt_policy",
        r"""ALTER TABLE source_catalog_mutation_receipt ADD CONSTRAINT "fk_catalog_receipt_policy" FOREIGN KEY (policy_id, source_system_id) REFERENCES source_scan_policy(id, source_system_id) ON DELETE CASCADE""",
    ),
    (
        "critical_data_elements",
        "fk_cde_approver",
        r"""ALTER TABLE critical_data_elements ADD CONSTRAINT "fk_cde_approver" FOREIGN KEY (approved_by) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "critical_data_elements",
        "fk_cde_creator",
        r"""ALTER TABLE critical_data_elements ADD CONSTRAINT "fk_cde_creator" FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "critical_data_elements",
        "fk_cde_domain",
        r"""ALTER TABLE critical_data_elements ADD CONSTRAINT "fk_cde_domain" FOREIGN KEY (data_domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "critical_data_elements",
        "fk_cde_owner",
        r"""ALTER TABLE critical_data_elements ADD CONSTRAINT "fk_cde_owner" FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "critical_data_elements",
        "fk_cde_retirer",
        r"""ALTER TABLE critical_data_elements ADD CONSTRAINT "fk_cde_retirer" FOREIGN KEY (retired_by) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "critical_data_elements",
        "fk_cde_steward",
        r"""ALTER TABLE critical_data_elements ADD CONSTRAINT "fk_cde_steward" FOREIGN KEY (steward_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "critical_data_elements",
        "fk_cde_term",
        r"""ALTER TABLE critical_data_elements ADD CONSTRAINT "fk_cde_term" FOREIGN KEY (business_term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "classification_assignments",
        "fk_classification_assignments_classification",
        r"""ALTER TABLE classification_assignments ADD CONSTRAINT "fk_classification_assignments_classification" FOREIGN KEY (classification_id) REFERENCES classifications(id) ON DELETE RESTRICT""",
    ),
    (
        "classification_assignments",
        "fk_classification_assignments_creator",
        r"""ALTER TABLE classification_assignments ADD CONSTRAINT "fk_classification_assignments_creator" FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "comment_revisions",
        "fk_comment_revisions_comment",
        r"""ALTER TABLE comment_revisions ADD CONSTRAINT "fk_comment_revisions_comment" FOREIGN KEY (comment_id) REFERENCES comments(id) ON DELETE RESTRICT""",
    ),
    (
        "comment_revisions",
        "fk_comment_revisions_editor",
        r"""ALTER TABLE comment_revisions ADD CONSTRAINT "fk_comment_revisions_editor" FOREIGN KEY (edited_by) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "comments",
        "fk_comments_author",
        r"""ALTER TABLE comments ADD CONSTRAINT "fk_comments_author" FOREIGN KEY (author_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "comments",
        "fk_comments_author_agent",
        r"""ALTER TABLE comments ADD CONSTRAINT "fk_comments_author_agent" FOREIGN KEY (author_agent_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "comments",
        "fk_comments_deleted_by",
        r"""ALTER TABLE comments ADD CONSTRAINT "fk_comments_deleted_by" FOREIGN KEY (deleted_by) REFERENCES users(id) ON DELETE SET NULL""",
    ),
    (
        "comments",
        "fk_comments_parent",
        r"""ALTER TABLE comments ADD CONSTRAINT "fk_comments_parent" FOREIGN KEY (parent_id) REFERENCES comments(id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract",
        "fk_contract_agent_requester",
        r"""ALTER TABLE data_use_contract ADD CONSTRAINT "fk_contract_agent_requester" FOREIGN KEY (requested_by_agent_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_action",
        "fk_data_issue_action_application_domain",
        r"""ALTER TABLE data_issue_action ADD CONSTRAINT "fk_data_issue_action_application_domain" FOREIGN KEY (application_domain_id) REFERENCES application_domain(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_action",
        "fk_data_issue_action_assignee",
        r"""ALTER TABLE data_issue_action ADD CONSTRAINT "fk_data_issue_action_assignee" FOREIGN KEY (assigned_to_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_action",
        "fk_data_issue_action_issue",
        r"""ALTER TABLE data_issue_action ADD CONSTRAINT "fk_data_issue_action_issue" FOREIGN KEY (issue_id) REFERENCES data_issue(id) ON DELETE CASCADE""",
    ),
    (
        "data_issue",
        "fk_data_issue_closer",
        r"""ALTER TABLE data_issue ADD CONSTRAINT "fk_data_issue_closer" FOREIGN KEY (closed_by) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_quality_condition",
        "fk_data_issue_condition_active_issue",
        r"""ALTER TABLE data_issue_quality_condition ADD CONSTRAINT "fk_data_issue_condition_active_issue" FOREIGN KEY (active_issue_id) REFERENCES data_issue(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_quality_condition",
        "fk_data_issue_condition_asset",
        r"""ALTER TABLE data_issue_quality_condition ADD CONSTRAINT "fk_data_issue_condition_asset" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_quality_condition",
        "fk_data_issue_condition_check",
        r"""ALTER TABLE data_issue_quality_condition ADD CONSTRAINT "fk_data_issue_condition_check" FOREIGN KEY (check_id) REFERENCES data_quality_check(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue",
        "fk_data_issue_current_revision",
        r"""ALTER TABLE data_issue ADD CONSTRAINT "fk_data_issue_current_revision" FOREIGN KEY (id, current_revision_id) REFERENCES data_issue_revision(issue_id, id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue",
        "fk_data_issue_domain",
        r"""ALTER TABLE data_issue ADD CONSTRAINT "fk_data_issue_domain" FOREIGN KEY (data_domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue",
        "fk_data_issue_duplicate",
        r"""ALTER TABLE data_issue ADD CONSTRAINT "fk_data_issue_duplicate" FOREIGN KEY (duplicate_of_id) REFERENCES data_issue(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_evidence",
        "fk_data_issue_evidence_action_same_issue",
        r"""ALTER TABLE data_issue_evidence ADD CONSTRAINT "fk_data_issue_evidence_action_same_issue" FOREIGN KEY (issue_id, action_id) REFERENCES data_issue_action(issue_id, id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_evidence",
        "fk_data_issue_evidence_issue",
        r"""ALTER TABLE data_issue_evidence ADD CONSTRAINT "fk_data_issue_evidence_issue" FOREIGN KEY (issue_id) REFERENCES data_issue(id) ON DELETE CASCADE""",
    ),
    (
        "data_issue_evidence",
        "fk_data_issue_evidence_result",
        r"""ALTER TABLE data_issue_evidence ADD CONSTRAINT "fk_data_issue_evidence_result" FOREIGN KEY (result_id) REFERENCES data_quality_result(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_evidence",
        "fk_data_issue_evidence_submitter",
        r"""ALTER TABLE data_issue_evidence ADD CONSTRAINT "fk_data_issue_evidence_submitter" FOREIGN KEY (submitted_by) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_evidence",
        "fk_data_issue_evidence_term_revision",
        r"""ALTER TABLE data_issue_evidence ADD CONSTRAINT "fk_data_issue_evidence_term_revision" FOREIGN KEY (business_term_revision_id) REFERENCES business_term_revision(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_external_link",
        "fk_data_issue_link_action_same_issue",
        r"""ALTER TABLE data_issue_external_link ADD CONSTRAINT "fk_data_issue_link_action_same_issue" FOREIGN KEY (issue_id, action_id) REFERENCES data_issue_action(issue_id, id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_external_link",
        "fk_data_issue_link_issue",
        r"""ALTER TABLE data_issue_external_link ADD CONSTRAINT "fk_data_issue_link_issue" FOREIGN KEY (issue_id) REFERENCES data_issue(id) ON DELETE CASCADE""",
    ),
    (
        "data_issue_quality_occurrence",
        "fk_data_issue_occurrence_condition",
        r"""ALTER TABLE data_issue_quality_occurrence ADD CONSTRAINT "fk_data_issue_occurrence_condition" FOREIGN KEY (condition_id) REFERENCES data_issue_quality_condition(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_quality_occurrence",
        "fk_data_issue_occurrence_issue",
        r"""ALTER TABLE data_issue_quality_occurrence ADD CONSTRAINT "fk_data_issue_occurrence_issue" FOREIGN KEY (issue_id) REFERENCES data_issue(id) ON DELETE CASCADE""",
    ),
    (
        "data_issue_quality_occurrence",
        "fk_data_issue_occurrence_result",
        r"""ALTER TABLE data_issue_quality_occurrence ADD CONSTRAINT "fk_data_issue_occurrence_result" FOREIGN KEY (result_id) REFERENCES data_quality_result(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue",
        "fk_data_issue_owner",
        r"""ALTER TABLE data_issue ADD CONSTRAINT "fk_data_issue_owner" FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue",
        "fk_data_issue_related",
        r"""ALTER TABLE data_issue ADD CONSTRAINT "fk_data_issue_related" FOREIGN KEY (related_issue_id) REFERENCES data_issue(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue",
        "fk_data_issue_reporter",
        r"""ALTER TABLE data_issue ADD CONSTRAINT "fk_data_issue_reporter" FOREIGN KEY (reporter_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_revision",
        "fk_data_issue_revision_event",
        r"""ALTER TABLE data_issue_revision ADD CONSTRAINT "fk_data_issue_revision_event" FOREIGN KEY (event_id) REFERENCES data_issue_event(id) ON DELETE SET NULL""",
    ),
    (
        "data_issue_revision",
        "fk_data_issue_revision_issue",
        r"""ALTER TABLE data_issue_revision ADD CONSTRAINT "fk_data_issue_revision_issue" FOREIGN KEY (issue_id) REFERENCES data_issue(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_revision",
        "fk_data_issue_revision_parent",
        r"""ALTER TABLE data_issue_revision ADD CONSTRAINT "fk_data_issue_revision_parent" FOREIGN KEY (issue_id, parent_revision_id) REFERENCES data_issue_revision(issue_id, id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue",
        "fk_data_issue_risk_actor",
        r"""ALTER TABLE data_issue ADD CONSTRAINT "fk_data_issue_risk_actor" FOREIGN KEY (risk_accepted_by) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_subject",
        "fk_data_issue_subject_application_domain",
        r"""ALTER TABLE data_issue_subject ADD CONSTRAINT "fk_data_issue_subject_application_domain" FOREIGN KEY (application_domain_id) REFERENCES application_domain(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_subject",
        "fk_data_issue_subject_asset",
        r"""ALTER TABLE data_issue_subject ADD CONSTRAINT "fk_data_issue_subject_asset" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_subject",
        "fk_data_issue_subject_contract",
        r"""ALTER TABLE data_issue_subject ADD CONSTRAINT "fk_data_issue_subject_contract" FOREIGN KEY (data_use_contract_id) REFERENCES data_use_contract(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_subject",
        "fk_data_issue_subject_domain",
        r"""ALTER TABLE data_issue_subject ADD CONSTRAINT "fk_data_issue_subject_domain" FOREIGN KEY (data_domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_subject",
        "fk_data_issue_subject_glossary",
        r"""ALTER TABLE data_issue_subject ADD CONSTRAINT "fk_data_issue_subject_glossary" FOREIGN KEY (glossary_id) REFERENCES glossary(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_subject",
        "fk_data_issue_subject_issue",
        r"""ALTER TABLE data_issue_subject ADD CONSTRAINT "fk_data_issue_subject_issue" FOREIGN KEY (issue_id) REFERENCES data_issue(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_subject",
        "fk_data_issue_subject_product",
        r"""ALTER TABLE data_issue_subject ADD CONSTRAINT "fk_data_issue_subject_product" FOREIGN KEY (data_product_id) REFERENCES data_product(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_subject",
        "fk_data_issue_subject_source",
        r"""ALTER TABLE data_issue_subject ADD CONSTRAINT "fk_data_issue_subject_source" FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_subject",
        "fk_data_issue_subject_term",
        r"""ALTER TABLE data_issue_subject ADD CONSTRAINT "fk_data_issue_subject_term" FOREIGN KEY (business_term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue_subject",
        "fk_data_issue_subject_use_case",
        r"""ALTER TABLE data_issue_subject ADD CONSTRAINT "fk_data_issue_subject_use_case" FOREIGN KEY (use_case_id) REFERENCES use_case(id) ON DELETE RESTRICT""",
    ),
    (
        "data_issue",
        "fk_data_issue_suggested_assignee",
        r"""ALTER TABLE data_issue ADD CONSTRAINT "fk_data_issue_suggested_assignee" FOREIGN KEY (suggested_assignee_id) REFERENCES users(id) ON DELETE SET NULL""",
    ),
    (
        "data_issue",
        "fk_data_issue_verifier",
        r"""ALTER TABLE data_issue ADD CONSTRAINT "fk_data_issue_verifier" FOREIGN KEY (verified_by) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_business_term",
        "fk_data_product_business_term_business_term",
        r"""ALTER TABLE data_product_business_term ADD CONSTRAINT "fk_data_product_business_term_business_term" FOREIGN KEY (business_term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_business_term",
        "fk_data_product_business_term_created_by",
        r"""ALTER TABLE data_product_business_term ADD CONSTRAINT "fk_data_product_business_term_created_by" FOREIGN KEY (created_by_user_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_business_term",
        "fk_data_product_business_term_data_product",
        r"""ALTER TABLE data_product_business_term ADD CONSTRAINT "fk_data_product_business_term_data_product" FOREIGN KEY (data_product_id) REFERENCES data_product(id) ON DELETE CASCADE""",
    ),
    (
        "data_product_business_term",
        "fk_data_product_business_term_introduced_revision",
        r"""ALTER TABLE data_product_business_term ADD CONSTRAINT "fk_data_product_business_term_introduced_revision" FOREIGN KEY (business_term_id, introduced_revision_id) REFERENCES business_term_revision(business_term_id, id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_business_term",
        "fk_data_product_business_term_retired_revision",
        r"""ALTER TABLE data_product_business_term ADD CONSTRAINT "fk_data_product_business_term_retired_revision" FOREIGN KEY (business_term_id, retired_revision_id) REFERENCES business_term_revision(business_term_id, id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_business_term",
        "fk_data_product_business_term_updated_by",
        r"""ALTER TABLE data_product_business_term ADD CONSTRAINT "fk_data_product_business_term_updated_by" FOREIGN KEY (updated_by_user_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product",
        "fk_data_product_domain",
        r"""ALTER TABLE data_product ADD CONSTRAINT "fk_data_product_domain" FOREIGN KEY (domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product",
        "fk_data_product_owner",
        r"""ALTER TABLE data_product ADD CONSTRAINT "fk_data_product_owner" FOREIGN KEY (data_product_owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract",
        "fk_data_use_contract_activity",
        r"""ALTER TABLE data_use_contract ADD CONSTRAINT fk_data_use_contract_activity FOREIGN KEY (use_case_activity_id) REFERENCES use_case_activity(id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract",
        "fk_data_use_contract_requested_by",
        r"""ALTER TABLE data_use_contract ADD CONSTRAINT "fk_data_use_contract_requested_by" FOREIGN KEY (requested_by_user_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "source_discovered_container",
        "fk_discovered_container_asset",
        r"""ALTER TABLE source_discovered_container ADD CONSTRAINT "fk_discovered_container_asset" FOREIGN KEY (imported_asset_id) REFERENCES asset(id) ON DELETE SET NULL""",
    ),
    (
        "source_discovered_container",
        "fk_discovered_container_parent",
        r"""ALTER TABLE source_discovered_container ADD CONSTRAINT "fk_discovered_container_parent" FOREIGN KEY (parent_id, source_system_id) REFERENCES source_discovered_container(id, source_system_id) ON DELETE RESTRICT""",
    ),
    (
        "source_discovered_container",
        "fk_discovered_container_run",
        r"""ALTER TABLE source_discovered_container ADD CONSTRAINT "fk_discovered_container_run" FOREIGN KEY (discovery_run_id, source_system_id) REFERENCES source_system_sync_run(id, source_system_id) ON DELETE CASCADE""",
    ),
    (
        "domain",
        "fk_domain_functional_owner",
        r"""ALTER TABLE domain ADD CONSTRAINT "fk_domain_functional_owner" FOREIGN KEY (functional_owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "domain",
        "fk_domain_parent",
        r"""ALTER TABLE domain ADD CONSTRAINT "fk_domain_parent" FOREIGN KEY (parent_domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "data_quality_assessment",
        "fk_dq_assessment_asset",
        r"""ALTER TABLE data_quality_assessment ADD CONSTRAINT "fk_dq_assessment_asset" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "data_quality_check",
        "fk_dq_check_asset",
        r"""ALTER TABLE data_quality_check ADD CONSTRAINT "fk_dq_check_asset" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "data_quality_result",
        "fk_dq_result_check",
        r"""ALTER TABLE data_quality_result ADD CONSTRAINT "fk_dq_result_check" FOREIGN KEY (check_id) REFERENCES data_quality_check(id) ON DELETE RESTRICT""",
    ),
    (
        "data_quality_result",
        "fk_dq_result_execution",
        r"""ALTER TABLE data_quality_result ADD CONSTRAINT "fk_dq_result_execution" FOREIGN KEY (execution_id) REFERENCES data_quality_execution(id) ON DELETE RESTRICT""",
    ),
    (
        "data_quality_result",
        "fk_dq_result_ingestion_run",
        r"""ALTER TABLE data_quality_result ADD CONSTRAINT fk_dq_result_ingestion_run FOREIGN KEY (ingestion_run_id) REFERENCES source_system_sync_run(id) ON DELETE SET NULL""",
    ),
    (
        "data_use_contract",
        "fk_duc_current_revision",
        r"""ALTER TABLE data_use_contract ADD CONSTRAINT "fk_duc_current_revision" FOREIGN KEY (id, current_revision_id) REFERENCES data_use_contract_revision(data_use_contract_id, id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract_data_product",
        "fk_duc_data_product_contract",
        r"""ALTER TABLE data_use_contract_data_product ADD CONSTRAINT "fk_duc_data_product_contract" FOREIGN KEY (data_use_contract_id) REFERENCES data_use_contract(id) ON DELETE CASCADE""",
    ),
    (
        "data_use_contract_data_product",
        "fk_duc_data_product_decision_actor",
        r"""ALTER TABLE data_use_contract_data_product ADD CONSTRAINT "fk_duc_data_product_decision_actor" FOREIGN KEY (decision_actor_user_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract_data_product",
        "fk_duc_data_product_owner",
        r"""ALTER TABLE data_use_contract_data_product ADD CONSTRAINT "fk_duc_data_product_owner" FOREIGN KEY (data_product_owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract_data_product",
        "fk_duc_data_product_product",
        r"""ALTER TABLE data_use_contract_data_product ADD CONSTRAINT "fk_duc_data_product_product" FOREIGN KEY (data_product_id) REFERENCES data_product(id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract",
        "fk_duc_effective_revision",
        r"""ALTER TABLE data_use_contract ADD CONSTRAINT "fk_duc_effective_revision" FOREIGN KEY (id, effective_revision_id) REFERENCES data_use_contract_revision(data_use_contract_id, id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract",
        "fk_duc_implemented_revision",
        r"""ALTER TABLE data_use_contract ADD CONSTRAINT "fk_duc_implemented_revision" FOREIGN KEY (id, implemented_revision_id) REFERENCES data_use_contract_revision(data_use_contract_id, id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract_data_product",
        "fk_duc_product_decision_revision",
        r"""ALTER TABLE data_use_contract_data_product ADD CONSTRAINT "fk_duc_product_decision_revision" FOREIGN KEY (data_use_contract_id, decision_revision_id) REFERENCES data_use_contract_revision(data_use_contract_id, id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract_revision",
        "fk_duc_revision_agent",
        r"""ALTER TABLE data_use_contract_revision ADD CONSTRAINT "fk_duc_revision_agent" FOREIGN KEY (created_by_agent_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract_revision",
        "fk_duc_revision_contract",
        r"""ALTER TABLE data_use_contract_revision ADD CONSTRAINT "fk_duc_revision_contract" FOREIGN KEY (data_use_contract_id) REFERENCES data_use_contract(id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract_revision",
        "fk_duc_revision_parent",
        r"""ALTER TABLE data_use_contract_revision ADD CONSTRAINT "fk_duc_revision_parent" FOREIGN KEY (data_use_contract_id, parent_revision_id) REFERENCES data_use_contract_revision(data_use_contract_id, id) ON DELETE RESTRICT""",
    ),
    (
        "data_use_contract_revision",
        "fk_duc_revision_user",
        r"""ALTER TABLE data_use_contract_revision ADD CONSTRAINT "fk_duc_revision_user" FOREIGN KEY (created_by_user_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "external_agent_token",
        "fk_external_agent_token_agent",
        r"""ALTER TABLE external_agent_token ADD CONSTRAINT "fk_external_agent_token_agent" FOREIGN KEY (agent_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "source_filter_group",
        "fk_filter_group_active_policy",
        r"""ALTER TABLE source_filter_group ADD CONSTRAINT "fk_filter_group_active_policy" FOREIGN KEY (active_policy_id, id, source_system_id) REFERENCES source_filter_group_policy(id, group_id, source_system_id)""",
    ),
    (
        "source_filter_group",
        "fk_filter_group_domain",
        r"""ALTER TABLE source_filter_group ADD CONSTRAINT fk_filter_group_domain FOREIGN KEY (domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "source_filter_group_member",
        "fk_filter_group_member_group",
        r"""ALTER TABLE source_filter_group_member ADD CONSTRAINT "fk_filter_group_member_group" FOREIGN KEY (group_id, source_system_id) REFERENCES source_filter_group(id, source_system_id) ON DELETE CASCADE""",
    ),
    (
        "glossary",
        "fk_glossary_domain",
        r"""ALTER TABLE glossary ADD CONSTRAINT "fk_glossary_domain" FOREIGN KEY (domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "glossary",
        "fk_glossary_owner",
        r"""ALTER TABLE glossary ADD CONSTRAINT "fk_glossary_owner" FOREIGN KEY (glossary_owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "glossary",
        "fk_glossary_parent",
        r"""ALTER TABLE glossary ADD CONSTRAINT "fk_glossary_parent" FOREIGN KEY (glossary_parent_id) REFERENCES glossary(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_attribute_asset_mapping",
        "fk_logical_attribute_asset_mapping_asset",
        r"""ALTER TABLE logical_attribute_asset_mapping ADD CONSTRAINT "fk_logical_attribute_asset_mapping_asset" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_attribute_asset_mapping",
        "fk_logical_attribute_asset_mapping_attribute",
        r"""ALTER TABLE logical_attribute_asset_mapping ADD CONSTRAINT "fk_logical_attribute_asset_mapping_attribute" FOREIGN KEY (logical_attribute_id) REFERENCES logical_attribute(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_attribute",
        "fk_logical_attribute_data_type",
        r"""ALTER TABLE logical_attribute ADD CONSTRAINT "fk_logical_attribute_data_type" FOREIGN KEY (logical_data_type_id) REFERENCES logical_data_type(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_attribute",
        "fk_logical_attribute_entity",
        r"""ALTER TABLE logical_attribute ADD CONSTRAINT "fk_logical_attribute_entity" FOREIGN KEY (logical_entity_id) REFERENCES logical_entity(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_data_model",
        "fk_logical_data_model_application_domain",
        r"""ALTER TABLE logical_data_model ADD CONSTRAINT "fk_logical_data_model_application_domain" FOREIGN KEY (application_domain_id) REFERENCES application_domain(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_data_model",
        "fk_logical_data_model_domain",
        r"""ALTER TABLE logical_data_model ADD CONSTRAINT "fk_logical_data_model_domain" FOREIGN KEY (data_domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_data_model_relationship",
        "fk_logical_data_model_relationship_source",
        r"""ALTER TABLE logical_data_model_relationship ADD CONSTRAINT "fk_logical_data_model_relationship_source" FOREIGN KEY (source_model_id) REFERENCES logical_data_model(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_data_model_relationship",
        "fk_logical_data_model_relationship_target",
        r"""ALTER TABLE logical_data_model_relationship ADD CONSTRAINT "fk_logical_data_model_relationship_target" FOREIGN KEY (target_model_id) REFERENCES logical_data_model(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_data_type",
        "fk_logical_data_type_model",
        r"""ALTER TABLE logical_data_type ADD CONSTRAINT "fk_logical_data_type_model" FOREIGN KEY (logical_data_model_id) REFERENCES logical_data_model(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_entity_asset_mapping",
        "fk_logical_entity_asset_mapping_asset",
        r"""ALTER TABLE logical_entity_asset_mapping ADD CONSTRAINT "fk_logical_entity_asset_mapping_asset" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_entity_asset_mapping",
        "fk_logical_entity_asset_mapping_entity",
        r"""ALTER TABLE logical_entity_asset_mapping ADD CONSTRAINT "fk_logical_entity_asset_mapping_entity" FOREIGN KEY (logical_entity_id) REFERENCES logical_entity(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_entity",
        "fk_logical_entity_model",
        r"""ALTER TABLE logical_entity ADD CONSTRAINT "fk_logical_entity_model" FOREIGN KEY (logical_data_model_id) REFERENCES logical_data_model(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_relationship_attribute_pair",
        "fk_logical_relationship_attribute_pair_relationship",
        r"""ALTER TABLE logical_relationship_attribute_pair ADD CONSTRAINT "fk_logical_relationship_attribute_pair_relationship" FOREIGN KEY (relationship_id, source_entity_id, target_entity_id) REFERENCES logical_relationship(id, source_entity_id, target_entity_id) ON DELETE RESTRICT""",
    ),
    (
        "logical_relationship_attribute_pair",
        "fk_logical_relationship_attribute_pair_source",
        r"""ALTER TABLE logical_relationship_attribute_pair ADD CONSTRAINT "fk_logical_relationship_attribute_pair_source" FOREIGN KEY (source_attribute_id, source_entity_id) REFERENCES logical_attribute(id, logical_entity_id) ON DELETE RESTRICT""",
    ),
    (
        "logical_relationship_attribute_pair",
        "fk_logical_relationship_attribute_pair_target",
        r"""ALTER TABLE logical_relationship_attribute_pair ADD CONSTRAINT "fk_logical_relationship_attribute_pair_target" FOREIGN KEY (target_attribute_id, target_entity_id) REFERENCES logical_attribute(id, logical_entity_id) ON DELETE RESTRICT""",
    ),
    (
        "logical_relationship",
        "fk_logical_relationship_model",
        r"""ALTER TABLE logical_relationship ADD CONSTRAINT "fk_logical_relationship_model" FOREIGN KEY (logical_data_model_id) REFERENCES logical_data_model(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_relationship",
        "fk_logical_relationship_source_entity",
        r"""ALTER TABLE logical_relationship ADD CONSTRAINT "fk_logical_relationship_source_entity" FOREIGN KEY (source_entity_id) REFERENCES logical_entity(id) ON DELETE RESTRICT""",
    ),
    (
        "logical_relationship",
        "fk_logical_relationship_target_entity",
        r"""ALTER TABLE logical_relationship ADD CONSTRAINT "fk_logical_relationship_target_entity" FOREIGN KEY (target_entity_id) REFERENCES logical_entity(id) ON DELETE RESTRICT""",
    ),
    (
        "marketplace_activity",
        "fk_marketplace_activity_user",
        r"""ALTER TABLE marketplace_activity ADD CONSTRAINT "fk_marketplace_activity_user" FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "source_filter_group_policy",
        "fk_policy_filter_group",
        r"""ALTER TABLE source_filter_group_policy ADD CONSTRAINT "fk_policy_filter_group" FOREIGN KEY (group_id, source_system_id) REFERENCES source_filter_group(id, source_system_id)""",
    ),
    (
        "data_product_asset",
        "fk_product_asset_claim",
        r"""ALTER TABLE data_product_asset ADD CONSTRAINT "fk_product_asset_claim" FOREIGN KEY (asset_id, family_id) REFERENCES asset(id, product_family_id) ON DELETE CASCADE""",
    ),
    (
        "data_product_asset",
        "fk_product_asset_family",
        r"""ALTER TABLE data_product_asset ADD CONSTRAINT "fk_product_asset_family" FOREIGN KEY (data_product_id, family_id) REFERENCES data_product(id, family_id) ON DELETE RESTRICT""",
    ),
    (
        "data_product",
        "fk_product_current_release",
        r"""ALTER TABLE data_product ADD CONSTRAINT "fk_product_current_release" FOREIGN KEY (id, current_published_version) REFERENCES data_product_release(data_product_id, version)""",
    ),
    (
        "data_product",
        "fk_product_family",
        r"""ALTER TABLE data_product ADD CONSTRAINT "fk_product_family" FOREIGN KEY (family_id) REFERENCES data_product_family(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_ownership_task",
        "fk_product_ownership_task_owner",
        r"""ALTER TABLE data_product_ownership_task ADD CONSTRAINT "fk_product_ownership_task_owner" FOREIGN KEY (data_product_owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_ownership_task",
        "fk_product_ownership_task_product",
        r"""ALTER TABLE data_product_ownership_task ADD CONSTRAINT "fk_product_ownership_task_product" FOREIGN KEY (data_product_id) REFERENCES data_product(id) ON DELETE CASCADE""",
    ),
    (
        "data_product",
        "fk_product_pending_owner",
        r"""ALTER TABLE data_product ADD CONSTRAINT "fk_product_pending_owner" FOREIGN KEY (pending_data_product_owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product",
        "fk_product_predecessor_family",
        r"""ALTER TABLE data_product ADD CONSTRAINT "fk_product_predecessor_family" FOREIGN KEY (predecessor_id, family_id, environment) REFERENCES data_product(id, family_id, environment) ON DELETE RESTRICT""",
    ),
    (
        "data_product_release",
        "fk_product_release_application",
        r"""ALTER TABLE data_product_release ADD CONSTRAINT "fk_product_release_application" FOREIGN KEY (actor_application_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_review",
        "fk_product_review_submitter",
        r"""ALTER TABLE data_product_review ADD CONSTRAINT fk_product_review_submitter FOREIGN KEY (submitted_by_user_id) REFERENCES users(id) ON DELETE SET NULL""",
    ),
    (
        "data_product_use_case",
        "fk_product_use_case_product",
        r"""ALTER TABLE data_product_use_case ADD CONSTRAINT "fk_product_use_case_product" FOREIGN KEY (data_product_id) REFERENCES data_product(id) ON DELETE CASCADE""",
    ),
    (
        "data_product_use_case",
        "fk_product_use_case_use_case",
        r"""ALTER TABLE data_product_use_case ADD CONSTRAINT "fk_product_use_case_use_case" FOREIGN KEY (use_case_id) REFERENCES use_case(id) ON DELETE CASCADE""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_created_by",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT "fk_relationship_created_by" FOREIGN KEY (created_by_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_creator_application",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT fk_relationship_creator_application FOREIGN KEY (creator_application_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_introduced_revision",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT "fk_relationship_introduced_revision" FOREIGN KEY (subject_term_id, introduced_revision_id) REFERENCES business_term_revision(business_term_id, id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_object",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT "fk_relationship_object" FOREIGN KEY (object_term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_owning_glossary",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT "fk_relationship_owning_glossary" FOREIGN KEY (owning_glossary_id) REFERENCES glossary(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_replaces",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT "fk_relationship_replaces" FOREIGN KEY (replaces_relationship_id) REFERENCES business_term_relationship(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_retired_revision",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT "fk_relationship_retired_revision" FOREIGN KEY (subject_term_id, retired_revision_id) REFERENCES business_term_revision(business_term_id, id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_subject",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT "fk_relationship_subject" FOREIGN KEY (subject_term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_subject_glossary",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT "fk_relationship_subject_glossary" FOREIGN KEY (subject_term_id, owning_glossary_id) REFERENCES business_term(id, glossary_id) ON DELETE RESTRICT""",
    ),
    (
        "relationship_type",
        "fk_relationship_type_created_by",
        r"""ALTER TABLE relationship_type ADD CONSTRAINT "fk_relationship_type_created_by" FOREIGN KEY (created_by_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "relationship_type",
        "fk_relationship_type_creator_application",
        r"""ALTER TABLE relationship_type ADD CONSTRAINT fk_relationship_type_creator_application FOREIGN KEY (creator_application_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "relationship_type",
        "fk_relationship_type_glossary",
        r"""ALTER TABLE relationship_type ADD CONSTRAINT "fk_relationship_type_glossary" FOREIGN KEY (glossary_id) REFERENCES glossary(id) ON DELETE RESTRICT""",
    ),
    (
        "relationship_type",
        "fk_relationship_type_retired_by",
        r"""ALTER TABLE relationship_type ADD CONSTRAINT "fk_relationship_type_retired_by" FOREIGN KEY (retired_by_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_type_scope",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT "fk_relationship_type_scope" FOREIGN KEY (owning_glossary_id, relationship_type_id) REFERENCES relationship_type(glossary_id, id) ON DELETE RESTRICT""",
    ),
    (
        "relationship_type",
        "fk_relationship_type_updated_by",
        r"""ALTER TABLE relationship_type ADD CONSTRAINT "fk_relationship_type_updated_by" FOREIGN KEY (updated_by_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "relationship_type",
        "fk_relationship_type_updater_application",
        r"""ALTER TABLE relationship_type ADD CONSTRAINT fk_relationship_type_updater_application FOREIGN KEY (updater_application_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_updated_by",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT "fk_relationship_updated_by" FOREIGN KEY (updated_by_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_relationship",
        "fk_relationship_updater_application",
        r"""ALTER TABLE business_term_relationship ADD CONSTRAINT fk_relationship_updater_application FOREIGN KEY (updater_application_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "data_product_release",
        "fk_release_predecessor_environment",
        r"""ALTER TABLE data_product_release ADD CONSTRAINT "fk_release_predecessor_environment" FOREIGN KEY (predecessor_release_id, family_id, environment) REFERENCES data_product_release(id, family_id, environment) ON DELETE RESTRICT""",
    ),
    (
        "data_product_release",
        "fk_release_product_family_environment",
        r"""ALTER TABLE data_product_release ADD CONSTRAINT "fk_release_product_family_environment" FOREIGN KEY (data_product_id, family_id, environment) REFERENCES data_product(id, family_id, environment) ON DELETE RESTRICT""",
    ),
    (
        "business_term_revision_property",
        "fk_revision_property_revision",
        r"""ALTER TABLE business_term_revision_property ADD CONSTRAINT "fk_revision_property_revision" FOREIGN KEY (revision_id) REFERENCES business_term_revision(id) ON DELETE RESTRICT""",
    ),
    (
        "source_scan_domain_rule",
        "fk_scan_domain_policy",
        r"""ALTER TABLE source_scan_domain_rule ADD CONSTRAINT "fk_scan_domain_policy" FOREIGN KEY (policy_id, source_system_id) REFERENCES source_scan_policy(id, source_system_id) ON DELETE CASCADE""",
    ),
    (
        "source_scan_operation",
        "fk_scan_operation_run_source",
        r"""ALTER TABLE source_scan_operation ADD CONSTRAINT fk_scan_operation_run_source FOREIGN KEY (run_id, source_system_id) REFERENCES source_system_sync_run(id, source_system_id) ON DELETE CASCADE""",
    ),
    (
        "source_scan_scope_rule",
        "fk_scan_scope_policy",
        r"""ALTER TABLE source_scan_scope_rule ADD CONSTRAINT "fk_scan_scope_policy" FOREIGN KEY (policy_id, source_system_id) REFERENCES source_scan_policy(id, source_system_id) ON DELETE CASCADE""",
    ),
    (
        "source_scan_submission",
        "fk_scan_submission_application",
        r"""ALTER TABLE source_scan_submission ADD CONSTRAINT fk_scan_submission_application FOREIGN KEY (application_request_id) REFERENCES application_catalog_scan_request(id) ON DELETE RESTRICT""",
    ),
    (
        "source_scan_submission",
        "fk_scan_submission_run",
        r"""ALTER TABLE source_scan_submission ADD CONSTRAINT fk_scan_submission_run FOREIGN KEY (run_id) REFERENCES source_system_sync_run(id) ON DELETE SET NULL""",
    ),
    (
        "source_system",
        "fk_source_active_scan_policy",
        r"""ALTER TABLE source_system ADD CONSTRAINT "fk_source_active_scan_policy" FOREIGN KEY (active_scan_policy_id, id) REFERENCES source_scan_policy(id, source_system_id) ON DELETE RESTRICT""",
    ),
    (
        "source_system",
        "fk_source_system_application_domain",
        r"""ALTER TABLE source_system ADD CONSTRAINT "fk_source_system_application_domain" FOREIGN KEY (application_domain_id) REFERENCES application_domain(id) ON DELETE RESTRICT""",
    ),
    (
        "source_system",
        "fk_source_system_application_owner",
        r"""ALTER TABLE source_system ADD CONSTRAINT "fk_source_system_application_owner" FOREIGN KEY (application_owner_id) REFERENCES users(id) ON DELETE SET NULL""",
    ),
    (
        "source_system_connection",
        "fk_source_system_connection_source_system",
        r"""ALTER TABLE source_system_connection ADD CONSTRAINT "fk_source_system_connection_source_system" FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE RESTRICT""",
    ),
    (
        "source_system",
        "fk_source_system_data_domain",
        r"""ALTER TABLE source_system ADD CONSTRAINT "fk_source_system_data_domain" FOREIGN KEY (data_domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "source_system_sync_run",
        "fk_source_system_sync_run_source_system",
        r"""ALTER TABLE source_system_sync_run ADD CONSTRAINT "fk_source_system_sync_run_source_system" FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE RESTRICT""",
    ),
    (
        "source_system_sync_schedule",
        "fk_source_system_sync_schedule_source_system",
        r"""ALTER TABLE source_system_sync_schedule ADD CONSTRAINT "fk_source_system_sync_schedule_source_system" FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE RESTRICT""",
    ),
    (
        "source_system_sync_run",
        "fk_sync_request_user",
        r"""ALTER TABLE source_system_sync_run ADD CONSTRAINT fk_sync_request_user FOREIGN KEY (requested_by_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "source_system_sync_run",
        "fk_sync_run_scan_policy",
        r"""ALTER TABLE source_system_sync_run ADD CONSTRAINT "fk_sync_run_scan_policy" FOREIGN KEY (scan_policy_id, source_system_id) REFERENCES source_scan_policy(id, source_system_id) ON DELETE RESTRICT""",
    ),
    (
        "tag_assignments",
        "fk_tag_assignments_tag",
        r"""ALTER TABLE tag_assignments ADD CONSTRAINT "fk_tag_assignments_tag" FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE""",
    ),
    (
        "tag_assignments",
        "fk_tag_assignments_user",
        r"""ALTER TABLE tag_assignments ADD CONSTRAINT "fk_tag_assignments_user" FOREIGN KEY (assigned_by) REFERENCES users(id) ON DELETE SET NULL""",
    ),
    (
        "business_term_asset_mapping",
        "fk_term_asset_mapping_asset",
        r"""ALTER TABLE business_term_asset_mapping ADD CONSTRAINT "fk_term_asset_mapping_asset" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE CASCADE""",
    ),
    (
        "business_term_asset_mapping",
        "fk_term_asset_mapping_term",
        r"""ALTER TABLE business_term_asset_mapping ADD CONSTRAINT "fk_term_asset_mapping_term" FOREIGN KEY (business_term_id) REFERENCES business_term(id) ON DELETE CASCADE""",
    ),
    (
        "business_term_revision",
        "fk_term_revision_created_by",
        r"""ALTER TABLE business_term_revision ADD CONSTRAINT "fk_term_revision_created_by" FOREIGN KEY (created_by_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_revision",
        "fk_term_revision_creator_application",
        r"""ALTER TABLE business_term_revision ADD CONSTRAINT fk_term_revision_creator_application FOREIGN KEY (creator_application_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_revision",
        "fk_term_revision_parent",
        r"""ALTER TABLE business_term_revision ADD CONSTRAINT "fk_term_revision_parent" FOREIGN KEY (business_term_id, parent_revision_id) REFERENCES business_term_revision(business_term_id, id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_revision",
        "fk_term_revision_published_by",
        r"""ALTER TABLE business_term_revision ADD CONSTRAINT "fk_term_revision_published_by" FOREIGN KEY (published_by_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_revision",
        "fk_term_revision_publisher_application",
        r"""ALTER TABLE business_term_revision ADD CONSTRAINT fk_term_revision_publisher_application FOREIGN KEY (publisher_application_id) REFERENCES external_agent(id) ON DELETE RESTRICT""",
    ),
    (
        "business_term_revision",
        "fk_term_revision_term",
        r"""ALTER TABLE business_term_revision ADD CONSTRAINT "fk_term_revision_term" FOREIGN KEY (business_term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "use_case_activity",
        "fk_use_case_activity_case",
        r"""ALTER TABLE use_case_activity ADD CONSTRAINT fk_use_case_activity_case FOREIGN KEY (use_case_id) REFERENCES use_case(id) ON DELETE CASCADE""",
    ),
    (
        "use_case_activity",
        "fk_use_case_activity_owner",
        r"""ALTER TABLE use_case_activity ADD CONSTRAINT fk_use_case_activity_owner FOREIGN KEY (owner_override_id) REFERENCES users(id) ON DELETE SET NULL""",
    ),
    (
        "use_case",
        "fk_use_case_domain",
        r"""ALTER TABLE use_case ADD CONSTRAINT "fk_use_case_domain" FOREIGN KEY (domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "use_case",
        "fk_use_case_owner",
        r"""ALTER TABLE use_case ADD CONSTRAINT "fk_use_case_owner" FOREIGN KEY (use_case_owner_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "use_case",
        "fk_use_case_strategic_assessor",
        r"""ALTER TABLE use_case ADD CONSTRAINT "fk_use_case_strategic_assessor" FOREIGN KEY (strategic_assessed_by_user_id) REFERENCES users(id) ON DELETE SET NULL""",
    ),
    (
        "use_case_strategic_driver",
        "fk_use_case_strategic_driver_case",
        r"""ALTER TABLE use_case_strategic_driver ADD CONSTRAINT "fk_use_case_strategic_driver_case" FOREIGN KEY (use_case_id) REFERENCES use_case(id) ON DELETE CASCADE""",
    ),
    (
        "use_case_strategic_driver",
        "fk_use_case_strategic_driver_driver",
        r"""ALTER TABLE use_case_strategic_driver ADD CONSTRAINT "fk_use_case_strategic_driver_driver" FOREIGN KEY (strategic_driver_id) REFERENCES strategic_driver(id) ON DELETE RESTRICT""",
    ),
    (
        "use_case_business_term",
        "fk_use_case_term_term",
        r"""ALTER TABLE use_case_business_term ADD CONSTRAINT "fk_use_case_term_term" FOREIGN KEY (business_term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "use_case_business_term",
        "fk_use_case_term_use_case",
        r"""ALTER TABLE use_case_business_term ADD CONSTRAINT "fk_use_case_term_use_case" FOREIGN KEY (use_case_id) REFERENCES use_case(id) ON DELETE CASCADE""",
    ),
    (
        "user_application_domain_responsibility",
        "fk_user_app_domain_resp_creator",
        r"""ALTER TABLE user_application_domain_responsibility ADD CONSTRAINT "fk_user_app_domain_resp_creator" FOREIGN KEY (created_by_user_id) REFERENCES users(id) ON DELETE SET NULL""",
    ),
    (
        "user_application_domain_responsibility",
        "fk_user_app_domain_resp_domain",
        r"""ALTER TABLE user_application_domain_responsibility ADD CONSTRAINT "fk_user_app_domain_resp_domain" FOREIGN KEY (application_domain_id) REFERENCES application_domain(id) ON DELETE CASCADE""",
    ),
    (
        "user_application_domain_responsibility",
        "fk_user_app_domain_resp_user",
        r"""ALTER TABLE user_application_domain_responsibility ADD CONSTRAINT "fk_user_app_domain_resp_user" FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "user_domain_responsibility",
        "fk_user_domain_responsibility_created_by",
        r"""ALTER TABLE user_domain_responsibility ADD CONSTRAINT "fk_user_domain_responsibility_created_by" FOREIGN KEY (created_by_user_id) REFERENCES users(id) ON DELETE SET NULL""",
    ),
    (
        "user_domain_responsibility",
        "fk_user_domain_responsibility_domain",
        r"""ALTER TABLE user_domain_responsibility ADD CONSTRAINT "fk_user_domain_responsibility_domain" FOREIGN KEY (domain_id) REFERENCES domain(id) ON DELETE CASCADE""",
    ),
    (
        "user_domain_responsibility",
        "fk_user_domain_responsibility_user",
        r"""ALTER TABLE user_domain_responsibility ADD CONSTRAINT "fk_user_domain_responsibility_user" FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "users",
        "fk_users_start_domain",
        r"""ALTER TABLE users ADD CONSTRAINT fk_users_start_domain FOREIGN KEY (start_domain_id) REFERENCES domain(id) ON DELETE SET NULL""",
    ),
    (
        "glossary_excel_import",
        "glossary_excel_import_ibfk_1",
        r"""ALTER TABLE glossary_excel_import ADD CONSTRAINT "glossary_excel_import_ibfk_1" FOREIGN KEY (glossary_id) REFERENCES glossary(id) ON DELETE CASCADE""",
    ),
    (
        "glossary_excel_import",
        "glossary_excel_import_ibfk_2",
        r"""ALTER TABLE glossary_excel_import ADD CONSTRAINT "glossary_excel_import_ibfk_2" FOREIGN KEY (uploaded_by) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "glossary_excel_import_row",
        "glossary_excel_import_row_ibfk_1",
        r"""ALTER TABLE glossary_excel_import_row ADD CONSTRAINT "glossary_excel_import_row_ibfk_1" FOREIGN KEY (import_id) REFERENCES glossary_excel_import(id) ON DELETE CASCADE""",
    ),
    (
        "lineage_source_scope",
        "lineage_source_scope_ibfk_1",
        r"""ALTER TABLE lineage_source_scope ADD CONSTRAINT "lineage_source_scope_ibfk_1" FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE CASCADE""",
    ),
    (
        "lineage_source_scope",
        "lineage_source_scope_ibfk_2",
        r"""ALTER TABLE lineage_source_scope ADD CONSTRAINT "lineage_source_scope_ibfk_2" FOREIGN KEY (application_domain_id) REFERENCES application_domain(id) ON DELETE RESTRICT""",
    ),
    (
        "marketplace_catalog_assignment",
        "marketplace_catalog_assignment_domain_id_fkey",
        r"""ALTER TABLE marketplace_catalog_assignment ADD CONSTRAINT marketplace_catalog_assignment_domain_id_fkey FOREIGN KEY (domain_id) REFERENCES domain(id) ON DELETE CASCADE""",
    ),
    (
        "marketplace_catalog_assignment",
        "marketplace_catalog_assignment_source_system_id_fkey",
        r"""ALTER TABLE marketplace_catalog_assignment ADD CONSTRAINT marketplace_catalog_assignment_source_system_id_fkey FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE CASCADE""",
    ),
    (
        "physical_mapping_analysis",
        "physical_mapping_analysis_ibfk_1",
        r"""ALTER TABLE physical_mapping_analysis ADD CONSTRAINT "physical_mapping_analysis_ibfk_1" FOREIGN KEY (requester_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "physical_mapping_analysis",
        "physical_mapping_analysis_ibfk_2",
        r"""ALTER TABLE physical_mapping_analysis ADD CONSTRAINT "physical_mapping_analysis_ibfk_2" FOREIGN KEY (logical_model_id) REFERENCES logical_data_model(id) ON DELETE RESTRICT""",
    ),
    (
        "physical_mapping_analysis",
        "physical_mapping_analysis_ibfk_3",
        r"""ALTER TABLE physical_mapping_analysis ADD CONSTRAINT "physical_mapping_analysis_ibfk_3" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "physical_mapping_suggestion",
        "physical_mapping_suggestion_ibfk_1",
        r"""ALTER TABLE physical_mapping_suggestion ADD CONSTRAINT "physical_mapping_suggestion_ibfk_1" FOREIGN KEY (analysis_id) REFERENCES physical_mapping_analysis(id) ON DELETE CASCADE""",
    ),
    (
        "physical_mapping_suggestion",
        "physical_mapping_suggestion_ibfk_2",
        r"""ALTER TABLE physical_mapping_suggestion ADD CONSTRAINT "physical_mapping_suggestion_ibfk_2" FOREIGN KEY (logical_entity_id) REFERENCES logical_entity(id) ON DELETE RESTRICT""",
    ),
    (
        "physical_mapping_suggestion",
        "physical_mapping_suggestion_ibfk_3",
        r"""ALTER TABLE physical_mapping_suggestion ADD CONSTRAINT "physical_mapping_suggestion_ibfk_3" FOREIGN KEY (logical_attribute_id) REFERENCES logical_attribute(id) ON DELETE RESTRICT""",
    ),
    (
        "physical_mapping_suggestion",
        "physical_mapping_suggestion_ibfk_4",
        r"""ALTER TABLE physical_mapping_suggestion ADD CONSTRAINT "physical_mapping_suggestion_ibfk_4" FOREIGN KEY (asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "physical_mapping_suggestion",
        "physical_mapping_suggestion_ibfk_5",
        r"""ALTER TABLE physical_mapping_suggestion ADD CONSTRAINT "physical_mapping_suggestion_ibfk_5" FOREIGN KEY (reviewer_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "product_compatibility_assessment",
        "product_compatibility_assessment_ibfk_1",
        r"""ALTER TABLE product_compatibility_assessment ADD CONSTRAINT "product_compatibility_assessment_ibfk_1" FOREIGN KEY (release_id) REFERENCES data_product_release(id) ON DELETE RESTRICT""",
    ),
    (
        "source_catalog_editor_draft",
        "source_catalog_editor_draft_ibfk_1",
        r"""ALTER TABLE source_catalog_editor_draft ADD CONSTRAINT "source_catalog_editor_draft_ibfk_1" FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "source_catalog_mutation_receipt",
        "source_catalog_mutation_receipt_ibfk_1",
        r"""ALTER TABLE source_catalog_mutation_receipt ADD CONSTRAINT "source_catalog_mutation_receipt_ibfk_1" FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "source_discovered_container",
        "source_discovered_container_ibfk_1",
        r"""ALTER TABLE source_discovered_container ADD CONSTRAINT "source_discovered_container_ibfk_1" FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE RESTRICT""",
    ),
    (
        "source_filter_group",
        "source_filter_group_ibfk_2",
        r"""ALTER TABLE source_filter_group ADD CONSTRAINT "source_filter_group_ibfk_2" FOREIGN KEY (author_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "source_filter_group",
        "source_filter_group_ibfk_3",
        r"""ALTER TABLE source_filter_group ADD CONSTRAINT "source_filter_group_ibfk_3" FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE RESTRICT""",
    ),
    (
        "source_filter_group_member",
        "source_filter_group_member_author_id_fkey",
        r"""ALTER TABLE source_filter_group_member ADD CONSTRAINT "source_filter_group_member_author_id_fkey" FOREIGN KEY (author_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "source_filter_group_member",
        "source_filter_group_member_user_id_fkey",
        r"""ALTER TABLE source_filter_group_member ADD CONSTRAINT "source_filter_group_member_user_id_fkey" FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE""",
    ),
    (
        "source_filter_group_policy",
        "source_filter_group_policy_ibfk_1",
        r"""ALTER TABLE source_filter_group_policy ADD CONSTRAINT "source_filter_group_policy_ibfk_1" FOREIGN KEY (author_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "source_lineage_observation",
        "source_lineage_observation_ibfk_1",
        r"""ALTER TABLE source_lineage_observation ADD CONSTRAINT "source_lineage_observation_ibfk_1" FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE RESTRICT""",
    ),
    (
        "source_lineage_observation",
        "source_lineage_observation_ibfk_2",
        r"""ALTER TABLE source_lineage_observation ADD CONSTRAINT "source_lineage_observation_ibfk_2" FOREIGN KEY (relationship_id) REFERENCES asset_relationship(id) ON DELETE RESTRICT""",
    ),
    (
        "source_lineage_observation",
        "source_lineage_observation_ibfk_3",
        r"""ALTER TABLE source_lineage_observation ADD CONSTRAINT "source_lineage_observation_ibfk_3" FOREIGN KEY (upstream_asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "source_lineage_observation",
        "source_lineage_observation_ibfk_4",
        r"""ALTER TABLE source_lineage_observation ADD CONSTRAINT "source_lineage_observation_ibfk_4" FOREIGN KEY (downstream_asset_id) REFERENCES asset(id) ON DELETE RESTRICT""",
    ),
    (
        "source_lineage_observation",
        "source_lineage_observation_ibfk_5",
        r"""ALTER TABLE source_lineage_observation ADD CONSTRAINT "source_lineage_observation_ibfk_5" FOREIGN KEY (first_run_id) REFERENCES source_system_sync_run(id) ON DELETE RESTRICT""",
    ),
    (
        "source_lineage_observation",
        "source_lineage_observation_ibfk_6",
        r"""ALTER TABLE source_lineage_observation ADD CONSTRAINT "source_lineage_observation_ibfk_6" FOREIGN KEY (last_run_id) REFERENCES source_system_sync_run(id) ON DELETE RESTRICT""",
    ),
    (
        "source_lineage_observation",
        "source_lineage_observation_ibfk_7",
        r"""ALTER TABLE source_lineage_observation ADD CONSTRAINT "source_lineage_observation_ibfk_7" FOREIGN KEY (scan_policy_id) REFERENCES source_scan_policy(id) ON DELETE RESTRICT""",
    ),
    (
        "source_scan_diagnostic",
        "source_scan_diagnostic_operation_id_fkey",
        r"""ALTER TABLE source_scan_diagnostic ADD CONSTRAINT source_scan_diagnostic_operation_id_fkey FOREIGN KEY (operation_id) REFERENCES source_scan_operation(id) ON DELETE CASCADE""",
    ),
    (
        "source_scan_domain_rule",
        "source_scan_domain_rule_ibfk_1",
        r"""ALTER TABLE source_scan_domain_rule ADD CONSTRAINT "source_scan_domain_rule_ibfk_1" FOREIGN KEY (domain_id) REFERENCES domain(id) ON DELETE RESTRICT""",
    ),
    (
        "source_scan_operation",
        "source_scan_operation_source_system_id_fkey",
        r"""ALTER TABLE source_scan_operation ADD CONSTRAINT source_scan_operation_source_system_id_fkey FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE CASCADE""",
    ),
    (
        "source_scan_policy",
        "source_scan_policy_ibfk_1",
        r"""ALTER TABLE source_scan_policy ADD CONSTRAINT "source_scan_policy_ibfk_1" FOREIGN KEY (author_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "source_scan_policy",
        "source_scan_policy_ibfk_2",
        r"""ALTER TABLE source_scan_policy ADD CONSTRAINT "source_scan_policy_ibfk_2" FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE CASCADE""",
    ),
    (
        "source_scan_scope_display",
        "source_scan_scope_display_run_id_fkey",
        r"""ALTER TABLE source_scan_scope_display ADD CONSTRAINT source_scan_scope_display_run_id_fkey FOREIGN KEY (run_id) REFERENCES source_system_sync_run(id) ON DELETE CASCADE""",
    ),
    (
        "source_scan_scope_history",
        "source_scan_scope_history_run_id_fkey",
        r"""ALTER TABLE source_scan_scope_history ADD CONSTRAINT source_scan_scope_history_run_id_fkey FOREIGN KEY (run_id) REFERENCES source_system_sync_run(id) ON DELETE CASCADE""",
    ),
    (
        "source_scan_submission",
        "source_scan_submission_requested_by_id_fkey",
        r"""ALTER TABLE source_scan_submission ADD CONSTRAINT source_scan_submission_requested_by_id_fkey FOREIGN KEY (requested_by_id) REFERENCES users(id) ON DELETE RESTRICT""",
    ),
    (
        "source_scan_telemetry",
        "source_scan_telemetry_run_id_fkey",
        r"""ALTER TABLE source_scan_telemetry ADD CONSTRAINT "source_scan_telemetry_run_id_fkey" FOREIGN KEY (run_id) REFERENCES source_system_sync_run(id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_catalog_work",
        "source_staged_catalog_work_run_id_fkey",
        r"""ALTER TABLE source_staged_catalog_work ADD CONSTRAINT "source_staged_catalog_work_run_id_fkey" FOREIGN KEY (run_id) REFERENCES source_staged_discovery(run_id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_catalog_work",
        "source_staged_catalog_work_source_id_fkey",
        r"""ALTER TABLE source_staged_catalog_work ADD CONSTRAINT "source_staged_catalog_work_source_id_fkey" FOREIGN KEY (source_id) REFERENCES source_system(id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_change",
        "source_staged_change_observation_id_fkey",
        r"""ALTER TABLE source_staged_change ADD CONSTRAINT "source_staged_change_observation_id_fkey" FOREIGN KEY (observation_id) REFERENCES source_staged_observation(id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_change",
        "source_staged_change_run_id_fkey",
        r"""ALTER TABLE source_staged_change ADD CONSTRAINT "source_staged_change_run_id_fkey" FOREIGN KEY (run_id) REFERENCES source_staged_discovery(run_id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_conflict",
        "source_staged_conflict_run_id_fkey",
        r"""ALTER TABLE source_staged_conflict ADD CONSTRAINT "source_staged_conflict_run_id_fkey" FOREIGN KEY (run_id) REFERENCES source_staged_discovery(run_id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_discovery",
        "source_staged_discovery_run_id_fkey",
        r"""ALTER TABLE source_staged_discovery ADD CONSTRAINT "source_staged_discovery_run_id_fkey" FOREIGN KEY (run_id) REFERENCES source_system_sync_run(id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_discovery",
        "source_staged_discovery_source_id_fkey",
        r"""ALTER TABLE source_staged_discovery ADD CONSTRAINT "source_staged_discovery_source_id_fkey" FOREIGN KEY (source_id) REFERENCES source_system(id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_finalization_receipt",
        "source_staged_finalization_receipt_run_id_fkey",
        r"""ALTER TABLE source_staged_finalization_receipt ADD CONSTRAINT source_staged_finalization_receipt_run_id_fkey FOREIGN KEY (run_id) REFERENCES source_system_sync_run(id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_observation",
        "source_staged_observation_page_id_fkey",
        r"""ALTER TABLE source_staged_observation ADD CONSTRAINT "source_staged_observation_page_id_fkey" FOREIGN KEY (page_id) REFERENCES source_staged_page(id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_observation",
        "source_staged_observation_run_id_fkey",
        r"""ALTER TABLE source_staged_observation ADD CONSTRAINT "source_staged_observation_run_id_fkey" FOREIGN KEY (run_id) REFERENCES source_staged_discovery(run_id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_observation",
        "source_staged_observation_source_id_fkey",
        r"""ALTER TABLE source_staged_observation ADD CONSTRAINT "source_staged_observation_source_id_fkey" FOREIGN KEY (source_id) REFERENCES source_system(id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_page",
        "source_staged_page_population_id_fkey",
        r"""ALTER TABLE source_staged_page ADD CONSTRAINT "source_staged_page_population_id_fkey" FOREIGN KEY (population_id) REFERENCES source_staged_population(id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_page",
        "source_staged_page_run_id_fkey",
        r"""ALTER TABLE source_staged_page ADD CONSTRAINT "source_staged_page_run_id_fkey" FOREIGN KEY (run_id) REFERENCES source_staged_discovery(run_id) ON DELETE CASCADE""",
    ),
    (
        "source_staged_population",
        "source_staged_population_run_id_fkey",
        r"""ALTER TABLE source_staged_population ADD CONSTRAINT "source_staged_population_run_id_fkey" FOREIGN KEY (run_id) REFERENCES source_staged_discovery(run_id) ON DELETE CASCADE""",
    ),
    (
        "taxonomy_source_mapping",
        "taxonomy_source_mapping_ibfk_1",
        r"""ALTER TABLE taxonomy_source_mapping ADD CONSTRAINT "taxonomy_source_mapping_ibfk_1" FOREIGN KEY (glossary_id) REFERENCES glossary(id) ON DELETE CASCADE""",
    ),
    (
        "taxonomy_source_mapping",
        "taxonomy_source_mapping_ibfk_2",
        r"""ALTER TABLE taxonomy_source_mapping ADD CONSTRAINT "taxonomy_source_mapping_ibfk_2" FOREIGN KEY (term_id) REFERENCES business_term(id) ON DELETE RESTRICT""",
    ),
    (
        "taxonomy_source_mapping",
        "taxonomy_source_mapping_ibfk_3",
        r"""ALTER TABLE taxonomy_source_mapping ADD CONSTRAINT "taxonomy_source_mapping_ibfk_3" FOREIGN KEY (relationship_type_id) REFERENCES relationship_type(id) ON DELETE RESTRICT""",
    ),
    (
        "unity_databricks_audit_event",
        "unity_databricks_audit_event_run_id_fkey",
        r"""ALTER TABLE unity_databricks_audit_event ADD CONSTRAINT unity_databricks_audit_event_run_id_fkey FOREIGN KEY (run_id) REFERENCES source_system_sync_run(id) ON DELETE RESTRICT""",
    ),
    (
        "unity_databricks_audit_event",
        "unity_databricks_audit_event_source_system_id_fkey",
        r"""ALTER TABLE unity_databricks_audit_event ADD CONSTRAINT unity_databricks_audit_event_source_system_id_fkey FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE CASCADE""",
    ),
    (
        "unity_lineage_schedule",
        "unity_lineage_schedule_source_system_id_fkey",
        r"""ALTER TABLE unity_lineage_schedule ADD CONSTRAINT unity_lineage_schedule_source_system_id_fkey FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE CASCADE""",
    ),
    (
        "unity_runtime_lineage_checkpoint",
        "unity_runtime_lineage_checkpoint_source_system_id_fkey",
        r"""ALTER TABLE unity_runtime_lineage_checkpoint ADD CONSTRAINT unity_runtime_lineage_checkpoint_source_system_id_fkey FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE CASCADE""",
    ),
    (
        "unity_runtime_lineage_window",
        "unity_runtime_lineage_window_run_id_fkey",
        r"""ALTER TABLE unity_runtime_lineage_window ADD CONSTRAINT unity_runtime_lineage_window_run_id_fkey FOREIGN KEY (run_id) REFERENCES source_system_sync_run(id) ON DELETE CASCADE""",
    ),
    (
        "unity_sql_extraction_checkpoint",
        "unity_sql_extraction_checkpoint_source_system_id_fkey",
        r"""ALTER TABLE unity_sql_extraction_checkpoint ADD CONSTRAINT unity_sql_extraction_checkpoint_source_system_id_fkey FOREIGN KEY (source_system_id) REFERENCES source_system(id) ON DELETE CASCADE""",
    ),
    (
        "unity_sql_extraction_phase",
        "unity_sql_extraction_phase_run_id_fkey",
        r"""ALTER TABLE unity_sql_extraction_phase ADD CONSTRAINT unity_sql_extraction_phase_run_id_fkey FOREIGN KEY (run_id) REFERENCES source_system_sync_run(id) ON DELETE CASCADE""",
    ),
)


INDEXES = (
    r"""CREATE INDEX ix_asset_absence_window ON asset USING btree (source_system_id, id) WHERE ((origin = 'discovered'::asset_origin) AND (status = ANY (ARRAY['active'::asset_status, 'deprecated'::asset_status])) AND scan_eligible)""",
    r"""CREATE INDEX ix_asset_discovery_container_source ON asset USING btree (discovery_container_id, source_system_id) WHERE (discovery_container_id IS NOT NULL)""",
    r"""CREATE INDEX ix_asset_eligible_name_id ON asset USING btree (name, id) WHERE (scan_eligible IS TRUE)""",
    r"""CREATE INDEX ix_asset_eligible_source ON asset USING btree (scan_eligible, source_system_id)""",
    r"""CREATE INDEX ix_asset_history_actor ON asset_history USING btree (actor_kind, actor_id, created_at)""",
    r"""CREATE INDEX ix_asset_history_asset_created ON asset_history USING btree (asset_id, created_at DESC, id DESC)""",
    r"""CREATE INDEX ix_asset_history_scan_run ON asset_history USING btree (scan_run_id)""",
    r"""CREATE INDEX ix_asset_history_source_created ON asset_history USING btree (change_source, created_at)""",
    r"""CREATE INDEX ix_asset_inventory_search ON asset USING gin (marketplace_search_key(((name)::text COLLATE "C")) public.gin_trgm_ops, marketplace_search_key(((display_name)::text COLLATE "C")) public.gin_trgm_ops, marketplace_search_key((description COLLATE "C")) public.gin_trgm_ops, marketplace_search_key(((external_qualified_name)::text COLLATE "C")) public.gin_trgm_ops)""",
    r"""CREATE INDEX ix_asset_scope_override_desc ON asset USING btree (external_qualified_name COLLATE "C", ((source_system_id - 0)), id) WHERE ((data_domain_id IS NOT NULL) OR (((assignment_mode)::text COLLATE "C") <> 'inherited'::text))""",
    r"""CREATE INDEX ix_asset_scope_override_root ON asset USING btree (external_qualified_name, ((source_system_id + 0)), id) WHERE ((data_domain_id IS NOT NULL) OR (((assignment_mode)::text COLLATE "C") <> 'inherited'::text))""",
    r"""CREATE INDEX ix_asset_source_external_id_c ON asset USING btree (source_system_id, external_id COLLATE "C")""",
    r"""CREATE INDEX ix_asset_source_locator_c ON asset USING btree (source_system_id, external_qualified_name COLLATE "C")""",
    r"""CREATE INDEX ix_business_term_referenced_concept ON business_term USING btree (referenced_business_concept_id)""",
    r"""CREATE INDEX ix_data_product_review_submitted_by_user_id ON data_product_review USING btree (submitted_by_user_id)""",
    r"""CREATE INDEX ix_data_use_contract_use_case_activity_id ON data_use_contract USING btree (use_case_activity_id)""",
    r"""CREATE INDEX ix_discovered_container_finalize ON source_discovered_container USING btree (source_system_id, kind, id)""",
    r"""CREATE INDEX ix_discovered_container_imported_asset ON source_discovered_container USING btree (imported_asset_id) WHERE (imported_asset_id IS NOT NULL)""",
    r"""CREATE INDEX ix_discovered_container_parent_source ON source_discovered_container USING btree (parent_id, source_system_id) WHERE (parent_id IS NOT NULL)""",
    r"""CREATE INDEX ix_discovered_container_source_imported ON source_discovered_container USING btree (source_system_id, imported_asset_id) WHERE (imported_asset_id IS NOT NULL)""",
    r"""CREATE INDEX ix_dq_result_ingestion_run ON data_quality_result USING btree (ingestion_run_id)""",
    r"""CREATE INDEX ix_lineage_observation_finalize ON source_lineage_observation USING btree (last_run_id, id)""",
    r"""CREATE INDEX ix_marketplace_catalog_assignment_domain_id ON marketplace_catalog_assignment USING btree (domain_id)""",
    r"""CREATE INDEX ix_product_review_queue ON data_product_review USING btree (status, id)""",
    r"""CREATE INDEX ix_scan_operation_source_time ON source_scan_operation USING btree (source_system_id, created_at, id)""",
    r"""CREATE INDEX ix_scan_scope_display_page ON source_scan_scope_display USING btree (run_id, epoch, started_at, scope_id)""",
    r"""CREATE INDEX ix_scan_scope_history_order ON source_scan_scope_history USING btree (run_id, started_at, id)""",
    r"""CREATE INDEX ix_scan_submission_run ON source_scan_submission USING btree (run_id, id)""",
    r"""CREATE INDEX ix_source_staged_discovery_source_id ON source_staged_discovery USING btree (source_id)""",
    r"""CREATE INDEX ix_source_staged_page_run_id ON source_staged_page USING btree (run_id)""",
    r"""CREATE INDEX ix_staged_catalog_claim ON source_staged_catalog_work USING btree (status, updated_at, id)""",
    r"""CREATE INDEX ix_staged_catalog_run ON source_staged_catalog_work USING btree (run_id, epoch, status)""",
    r"""CREATE INDEX ix_staged_catalog_source ON source_staged_catalog_work USING btree (source_id, status, lease_expires_at)""",
    r"""CREATE INDEX ix_staged_change_accepted_targets ON source_staged_change USING btree (((run_id + 0)), epoch, matched_asset_id, id) WHERE ((matched_asset_id IS NOT NULL) AND (observation_id IS NOT NULL) AND ((category)::text <> 'withheld'::text))""",
    r"""CREATE INDEX ix_staged_change_history ON source_staged_change USING btree (applied_asset_id, id)""",
    r"""CREATE INDEX ix_staged_change_locator ON source_staged_change USING btree (run_id, epoch, locator)""",
    r"""CREATE INDEX ix_staged_change_missing ON source_staged_change USING btree (run_id, epoch, id) WHERE ((category)::text = 'potentially_missing'::text)""",
    r"""CREATE INDEX ix_staged_change_observation ON source_staged_change USING btree (observation_id)""",
    r"""CREATE INDEX ix_staged_change_target ON source_staged_change USING btree (run_id, epoch, matched_asset_id)""",
    r"""CREATE INDEX ix_staged_change_unapplied ON source_staged_change USING btree (run_id, epoch, id) WHERE ((category NOT IN ('withheld', 'potentially_missing')) AND (applied_asset_id IS NULL))""",
    r"""CREATE INDEX ix_staged_change_unverified ON source_staged_change USING btree (run_id, epoch, id) WHERE ((category NOT IN ('withheld', 'potentially_missing')) AND (verified IS FALSE))""",
    r"""CREATE INDEX ix_staged_change_withheld ON source_staged_change USING btree (run_id, epoch, locator, id) WHERE ((category)::text = 'withheld'::text)""",
    r"""CREATE INDEX ix_staged_discovery_cleanup ON source_staged_discovery USING btree (phase, updated_at)""",
    r"""CREATE INDEX ix_staged_enumeration_locator ON source_staged_finalization_receipt USING btree (md5((payload #>> '{enumeration,container_identity}'::text[])), ((run_id + 0)), epoch, id) WHERE ((stage)::text = 'application_enumeration'::text)""",
    r"""CREATE INDEX ix_staged_finalization_pending ON source_staged_finalization_receipt USING btree (run_id, epoch, stage, done, id)""",
    r"""CREATE INDEX ix_staged_missing_asset ON source_staged_change USING btree (matched_asset_id, run_id, epoch) WHERE ((category)::text = 'potentially_missing'::text)""",
    r"""CREATE INDEX ix_staged_missing_claim_key ON source_staged_change USING btree (((run_id + 0)), epoch, key) WHERE ((category)::text = 'potentially_missing'::text)""",
    r"""CREATE INDEX ix_staged_observation_identity_lookup ON source_staged_observation USING btree (run_id, epoch, md5(provider_identity))""",
    r"""CREATE INDEX ix_staged_observation_locator ON source_staged_observation USING btree (run_id, epoch, locator_key)""",
    r"""CREATE INDEX ix_staged_observation_locator_lookup ON source_staged_observation USING btree (run_id, epoch, md5(locator))""",
    r"""CREATE INDEX ix_staged_observation_page ON source_staged_observation USING btree (page_id)""",
    r"""CREATE INDEX ix_staged_observation_parent_point ON source_staged_observation USING btree (locator_key, ((run_id + 0)), epoch)""",
    r"""CREATE INDEX ix_staged_observation_replay ON source_staged_observation USING btree (run_id, epoch, id)""",
    r"""CREATE INDEX ix_staged_observation_version_point ON source_staged_observation USING btree (identity_key, ((run_id + 0)), epoch)""",
    r"""CREATE INDEX ix_staged_page_lineage ON source_staged_page USING gin (lineage)""",
    r"""CREATE INDEX ix_staged_page_token ON source_staged_page USING btree (population_id, request_hash)""",
    r"""CREATE INDEX ix_staged_population_catalog ON source_staged_population USING btree (run_id, epoch, md5(catalog), status, id)""",
    r"""CREATE INDEX ix_staged_population_locator_lookup ON source_staged_population USING btree (run_id, epoch, md5(locator))""",
    r"""CREATE INDEX ix_staged_population_pending ON source_staged_population USING btree (run_id, epoch, status, id)""",
    r"""CREATE INDEX ix_staged_receipt_cleanup ON source_staged_finalization_receipt USING btree (run_id, id) WHERE ((stage)::text <> 'application_enumeration'::text)""",
    r"""CREATE INDEX ix_staged_validation_identity ON source_staged_observation USING btree (((run_id)::bigint), epoch, identity_key, id)""",
    r"""CREATE INDEX ix_staged_validation_locator ON source_staged_observation USING btree (((run_id)::bigint), epoch, locator_key, id)""",
    r"""CREATE INDEX ix_sync_queued_equivalence ON source_system_sync_run USING btree (source_system_id, coalescing_digest, id) WHERE ((status = 'queued'::source_system_sync_status) AND (started_at IS NULL))""",
    r"""CREATE INDEX ix_sync_source_queue ON source_system_sync_run USING btree (source_system_id, status, id)""",
    r"""CREATE INDEX ix_unity_databricks_audit_event_event_time ON unity_databricks_audit_event USING btree (event_time)""",
    r"""CREATE INDEX ix_unity_lineage_schedule_due ON unity_lineage_schedule USING btree (is_enabled, next_run_at)""",
    r"""CREATE INDEX ix_use_case_activity_owner_override_id ON use_case_activity USING btree (owner_override_id)""",
    r"""CREATE INDEX ix_use_case_activity_use_case_id ON use_case_activity USING btree (use_case_id)""",
    r"""CREATE INDEX ix_use_case_keyword_exact_name ON use_case USING btree (lower((name)::text))""",
    r"""CREATE INDEX ix_use_case_keyword_text ON use_case USING gin (marketplace_search_key(((((((name)::text || ' '::text) || description) || ' '::text) || business_objective) COLLATE "C")) public.gin_trgm_ops)""",
    r"""CREATE INDEX ix_users_start_domain_id ON users USING btree (start_domain_id)""",
    r"""CREATE UNIQUE INDEX uq_filter_group_domain ON source_filter_group USING btree (source_system_id, domain_id) WHERE (deleted_at IS NULL)""",
    r"""CREATE UNIQUE INDEX uq_filter_group_name ON source_filter_group USING btree (source_system_id, name) WHERE ((deleted_at IS NULL) AND (domain_id IS NULL))""",
    r"""CREATE UNIQUE INDEX uq_filter_group_rule ON source_filter_group USING btree (source_system_id, source_rule_key) WHERE (deleted_at IS NULL)""",
    r"""CREATE UNIQUE INDEX uq_staged_observation_claim ON source_staged_change USING btree (((observation_id + 0))) WHERE ((observation_id IS NOT NULL) AND ((key)::text = (('o:'::text || (observation_id)::text) COLLATE "C")))""",
    r"""CREATE UNIQUE INDEX uq_use_case_activity_normalized_name ON use_case_activity USING btree (use_case_id, lower(btrim((name)::text)))""",
)


def upgrade() -> None:
    # Deferred relationship creation supports cycles without weakening referential integrity.
    for _table, _name, definition in FOREIGN_KEYS:
        execute(definition)
    for definition in INDEXES:
        execute(definition)


def downgrade() -> None:
    # Relationships must remain enforced while business data is retained.
    require_empty_business_data()
    for definition in reversed(INDEXES):
        name = definition.split("INDEX ", 1)[1].split(" ", 1)[0].strip('"')
        op.drop_index(name)
    for table, name, _definition in reversed(FOREIGN_KEYS):
        op.drop_constraint(name, table, type_="foreignkey")

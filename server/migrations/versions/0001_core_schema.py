"""Create the frozen PostgreSQL identity and installation schema."""

from alembic import op

from migrations.baseline import (
    execute,
    install_foundations,
    install_timestamp_trigger,
    remove_foundations,
    require_empty_business_data,
    require_new_catalogue,
)

revision = "pg_0001_core_schema"
down_revision = None
branch_labels = None
depends_on = None

# Native named enums are shared across the grouped table revisions.
ENUMS = (
    (
        "application_domain_responsibility_role",
        r"""CREATE TYPE application_domain_responsibility_role AS ENUM ('application_domain_owner', 'data_custodian', 'data_engineer')""",
    ),
    (
        "asset_attribute_data_type",
        r"""CREATE TYPE asset_attribute_data_type AS ENUM ('string', 'text', 'integer', 'decimal', 'boolean', 'date', 'datetime', 'json')""",
    ),
    (
        "asset_origin",
        r"""CREATE TYPE asset_origin AS ENUM ('manual', 'discovered')""",
    ),
    (
        "asset_status",
        r"""CREATE TYPE asset_status AS ENUM ('active', 'deprecated', 'archived', 'missing')""",
    ),
    (
        "business_rule_severity",
        r"""CREATE TYPE business_rule_severity AS ENUM ('low', 'medium', 'high', 'critical')""",
    ),
    (
        "business_rule_status",
        r"""CREATE TYPE business_rule_status AS ENUM ('draft', 'published', 'retired')""",
    ),
    (
        "business_rule_type",
        r"""CREATE TYPE business_rule_type AS ENUM ('VALIDATION', 'DERIVATION', 'CALCULATION', 'CLASSIFICATION', 'RELATIONSHIP', 'CONSTRAINT', 'ELIGIBILITY', 'RECONCILIATION', 'TRANSFORMATION', 'OTHER')""",
    ),
    (
        "business_term_kind",
        r"""CREATE TYPE business_term_kind AS ENUM ('business_term', 'business_object', 'business_attribute')""",
    ),
    (
        "business_term_revision_state",
        r"""CREATE TYPE business_term_revision_state AS ENUM ('draft', 'published', 'superseded', 'discarded')""",
    ),
    (
        "business_term_status",
        r"""CREATE TYPE business_term_status AS ENUM ('draft', 'published')""",
    ),
    (
        "business_value_category",
        r"""CREATE TYPE business_value_category AS ENUM ('COST_REDUCTION', 'REVENUE_GROWTH', 'PRODUCTIVITY', 'CUSTOMER_EXPERIENCE', 'RISK_REDUCTION', 'QUALITY', 'STRATEGIC_ALIGNMENT', 'INNOVATION', 'SUSTAINABILITY', 'OTHER')""",
    ),
    (
        "business_value_frequency",
        r"""CREATE TYPE business_value_frequency AS ENUM ('ONE_OFF', 'RECURRING')""",
    ),
    (
        "business_value_impact",
        r"""CREATE TYPE business_value_impact AS ENUM ('LOW', 'MEDIUM', 'HIGH')""",
    ),
    (
        "business_value_period",
        r"""CREATE TYPE business_value_period AS ENUM ('MONTHLY', 'QUARTERLY', 'YEARLY')""",
    ),
    (
        "business_value_source",
        r"""CREATE TYPE business_value_source AS ENUM ('MANUAL', 'AI_GENERATED')""",
    ),
    (
        "business_value_type",
        r"""CREATE TYPE business_value_type AS ENUM ('QUANTITATIVE', 'QUALITATIVE')""",
    ),
    (
        "cde_criticality",
        r"""CREATE TYPE cde_criticality AS ENUM ('MEDIUM', 'HIGH', 'CRITICAL')""",
    ),
    (
        "cde_status",
        r"""CREATE TYPE cde_status AS ENUM ('PROPOSED', 'APPROVED', 'RETIRED')""",
    ),
    (
        "data_issue_action_status",
        r"""CREATE TYPE data_issue_action_status AS ENUM ('TODO', 'IN_PROGRESS', 'BLOCKED', 'DONE', 'CANCELLED')""",
    ),
    (
        "data_issue_category",
        r"""CREATE TYPE data_issue_category AS ENUM ('QUALITY', 'COVERAGE', 'SEMANTICS', 'GOVERNANCE', 'PRODUCT_CONTRACT', 'ACCESS')""",
    ),
    (
        "data_issue_closure_outcome",
        r"""CREATE TYPE data_issue_closure_outcome AS ENUM ('REMEDIATED', 'DUPLICATE', 'INVALID', 'WITHDRAWN', 'RISK_ACCEPTED')""",
    ),
    (
        "data_issue_non_quality_type",
        r"""CREATE TYPE data_issue_non_quality_type AS ENUM ('BUSINESS_TERM', 'DATA_ASSET', 'DATA_PRODUCT', 'DATA_USE', 'METADATA', 'OWNERSHIP', 'ACCESS', 'OTHER')""",
    ),
    (
        "data_issue_origin",
        r"""CREATE TYPE data_issue_origin AS ENUM ('MANUAL', 'DQ_MONITORING', 'API', 'IMPORT')""",
    ),
    (
        "data_issue_priority",
        r"""CREATE TYPE data_issue_priority AS ENUM ('low', 'medium', 'high', 'critical')""",
    ),
    (
        "data_issue_quality_dimension",
        r"""CREATE TYPE data_issue_quality_dimension AS ENUM ('COMPLETENESS', 'ACCURACY', 'CONSISTENCY', 'VALIDITY', 'TIMELINESS', 'UNIQUENESS', 'INTEGRITY', 'AVAILABILITY', 'OTHER')""",
    ),
    (
        "data_issue_severity",
        r"""CREATE TYPE data_issue_severity AS ENUM ('low', 'medium', 'high', 'critical')""",
    ),
    (
        "data_issue_status",
        r"""CREATE TYPE data_issue_status AS ENUM ('NEW', 'TRIAGE', 'PLANNED', 'IN_PROGRESS', 'VERIFICATION', 'CLOSED')""",
    ),
    (
        "data_issue_subject_role",
        r"""CREATE TYPE data_issue_subject_role AS ENUM ('PRIMARY', 'AFFECTED', 'ROOT_CAUSE')""",
    ),
    (
        "data_issue_verification_method",
        r"""CREATE TYPE data_issue_verification_method AS ENUM ('DATA_QUALITY_CHECK', 'DATA_COMPARISON', 'MANUAL_VALIDATION', 'BUSINESS_VALIDATION', 'TECHNICAL_VALIDATION', 'OTHER')""",
    ),
    (
        "data_issue_verification_result",
        r"""CREATE TYPE data_issue_verification_result AS ENUM ('PASSED', 'FAILED')""",
    ),
    (
        "data_product_business_term_state",
        r"""CREATE TYPE data_product_business_term_state AS ENUM ('draft', 'published', 'retired')""",
    ),
    (
        "data_product_ownership_task_status",
        r"""CREATE TYPE data_product_ownership_task_status AS ENUM ('pending', 'completed', 'superseded')""",
    ),
    (
        "data_product_status",
        r"""CREATE TYPE data_product_status AS ENUM ('ideation', 'design', 'build', 'published', 'contained', 'retired')""",
    ),
    (
        "data_product_type",
        r"""CREATE TYPE data_product_type AS ENUM ('source-system aligned', 'subject-oriented', 'use case-specific')""",
    ),
    (
        "data_product_update_frequency",
        r"""CREATE TYPE data_product_update_frequency AS ENUM ('real-time', 'hourly', 'daily', 'weekly', 'monthly', 'one-off extract')""",
    ),
    (
        "data_quality_check_severity",
        r"""CREATE TYPE data_quality_check_severity AS ENUM ('low', 'medium', 'high', 'critical')""",
    ),
    (
        "data_quality_check_status",
        r"""CREATE TYPE data_quality_check_status AS ENUM ('active', 'inactive', 'deprecated')""",
    ),
    (
        "data_quality_execution_status",
        r"""CREATE TYPE data_quality_execution_status AS ENUM ('running', 'completed', 'failed', 'cancelled')""",
    ),
    (
        "data_quality_rag_status",
        r"""CREATE TYPE data_quality_rag_status AS ENUM ('green', 'amber', 'red', 'unknown')""",
    ),
    (
        "data_quality_record_status",
        r"""CREATE TYPE data_quality_record_status AS ENUM ('current', 'archived')""",
    ),
    (
        "data_quality_result_outcome",
        r"""CREATE TYPE data_quality_result_outcome AS ENUM ('pass', 'warn', 'fail', 'error')""",
    ),
    (
        "data_use_contract_approval_status",
        r"""CREATE TYPE data_use_contract_approval_status AS ENUM ('pending', 'approved', 'rejected')""",
    ),
    (
        "data_use_contract_status",
        r"""CREATE TYPE data_use_contract_status AS ENUM ('proposed', 'approved', 'rejected', 'implemented')""",
    ),
    (
        "duc_revision_status",
        r"""CREATE TYPE duc_revision_status AS ENUM ('draft', 'committed', 'approved', 'superseded')""",
    ),
    (
        "duc_revision_type",
        r"""CREATE TYPE duc_revision_type AS ENUM ('requested', 'addendum', 'approval', 'amendment', 'rejection')""",
    ),
    (
        "external_client_kind",
        r"""CREATE TYPE external_client_kind AS ENUM ('external_agent', 'external_application')""",
    ),
    (
        "glossary_status",
        r"""CREATE TYPE glossary_status AS ENUM ('public', 'private')""",
    ),
    (
        "logical_association_status",
        r"""CREATE TYPE logical_association_status AS ENUM ('active', 'retired')""",
    ),
    (
        "logical_data_model_relationship_type",
        r"""CREATE TYPE logical_data_model_relationship_type AS ENUM ('RELATED_TO', 'EXTENDS', 'SPECIALIZES', 'DEPENDS_ON', 'SUPERSEDES')""",
    ),
    (
        "logical_mapping_type",
        r"""CREATE TYPE logical_mapping_type AS ENUM ('EXACT', 'PARTIAL', 'SPECIALIZATION', 'GENERALIZATION', 'DERIVED', 'UNSPECIFIED')""",
    ),
    (
        "logical_object_status",
        r"""CREATE TYPE logical_object_status AS ENUM ('draft', 'published', 'retired')""",
    ),
    (
        "logical_relationship_cardinality",
        r"""CREATE TYPE logical_relationship_cardinality AS ENUM ('ZERO_OR_ONE', 'EXACTLY_ONE', 'ZERO_OR_MANY', 'ONE_OR_MANY', 'MANY', 'UNSPECIFIED')""",
    ),
    (
        "marketplace_activity_entity_type",
        r"""CREATE TYPE marketplace_activity_entity_type AS ENUM ('data_product', 'business_term', 'domain', 'glossary', 'use_case')""",
    ),
    (
        "marketplace_activity_event_type",
        r"""CREATE TYPE marketplace_activity_event_type AS ENUM ('view', 'open', 'favorite', 'search_click')""",
    ),
    (
        "product_declaration_source",
        r"""CREATE TYPE product_declaration_source AS ENUM ('submitted_yaml', 'submitted_json', 'generated_ui')""",
    ),
    (
        "product_publication_method",
        r"""CREATE TYPE product_publication_method AS ENUM ('steward_ui', 'programmatic')""",
    ),
    (
        "relationship_state",
        r"""CREATE TYPE relationship_state AS ENUM ('draft', 'published', 'retired')""",
    ),
    (
        "relationship_type_state",
        r"""CREATE TYPE relationship_type_state AS ENUM ('active', 'retired')""",
    ),
    (
        "semantic_distance_metric",
        r"""CREATE TYPE semantic_distance_metric AS ENUM ('cosine')""",
    ),
    (
        "semantic_embedding_type",
        r"""CREATE TYPE semantic_embedding_type AS ENUM ('core', 'context')""",
    ),
    (
        "semantic_entity_type",
        r"""CREATE TYPE semantic_entity_type AS ENUM ('data_product', 'business_term', 'use_case', 'data_issue')""",
    ),
    (
        "semantic_index_job_reason",
        r"""CREATE TYPE semantic_index_job_reason AS ENUM ('entity_created', 'entity_updated', 'relationship_changed', 'manual_reindex', 'model_changed', 'delete_entity')""",
    ),
    (
        "semantic_index_job_status",
        r"""CREATE TYPE semantic_index_job_status AS ENUM ('pending', 'processing', 'completed', 'failed', 'superseded', 'cancelled')""",
    ),
    (
        "semantic_index_record_status",
        r"""CREATE TYPE semantic_index_record_status AS ENUM ('pending', 'indexed', 'failed', 'stale', 'deleted')""",
    ),
    (
        "source_system_sync_status",
        r"""CREATE TYPE source_system_sync_status AS ENUM ('queued', 'running', 'succeeded', 'partially_succeeded', 'failed', 'cancelled')""",
    ),
    (
        "source_system_sync_trigger_type",
        r"""CREATE TYPE source_system_sync_trigger_type AS ENUM ('manual', 'scheduled', 'api')""",
    ),
    (
        "use_case_activity_type",
        r"""CREATE TYPE use_case_activity_type AS ENUM ('manual', 'automated', 'ai_agentic', 'hybrid')""",
    ),
    (
        "use_case_status",
        r"""CREATE TYPE use_case_status AS ENUM ('proposed', 'active', 'retired')""",
    ),
    (
        "use_case_strategic_importance",
        r"""CREATE TYPE use_case_strategic_importance AS ENUM ('critical', 'high', 'medium', 'low')""",
    ),
    (
        "use_case_type",
        r"""CREATE TYPE use_case_type AS ENUM ('offensive', 'defensive')""",
    ),
    (
        "user_domain_responsibility_role",
        r"""CREATE TYPE user_domain_responsibility_role AS ENUM ('steward', 'lead_data_steward', 'data_domain_owner')""",
    ),
    (
        "user_role",
        r"""CREATE TYPE user_role AS ENUM ('guest', 'admin', 'central_data_steward')""",
    ),
)

# Frozen DDL deliberately does not import mutable application models.
TABLES = (
    (
        "agent_conversation",
        r"""CREATE TABLE agent_conversation (
	id VARCHAR(36) COLLATE marketplace_ai_ci NOT NULL,
	owner_id INTEGER NOT NULL,
	title VARCHAR(255) COLLATE marketplace_ai_ci NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id)
)""",
    ),
    (
        "agent_generation_capacity",
        r"""CREATE TABLE agent_generation_capacity (
	id SERIAL NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id)
)""",
    ),
    (
        "agent_generation_lease",
        r"""CREATE TABLE agent_generation_lease (
	id VARCHAR(36) COLLATE marketplace_ai_ci NOT NULL,
	principal_id INTEGER NOT NULL,
	expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id)
)""",
    ),
    (
        "agent_message",
        r"""CREATE TABLE agent_message (
	id VARCHAR(36) COLLATE marketplace_ai_ci NOT NULL,
	conversation_id VARCHAR(36) COLLATE marketplace_ai_ci NOT NULL,
	request_id VARCHAR(36) COLLATE marketplace_ai_ci NOT NULL,
	position INTEGER NOT NULL,
	prompt TEXT COLLATE marketplace_ai_ci NOT NULL,
	answer TEXT COLLATE marketplace_ai_ci NOT NULL,
	status VARCHAR(16) COLLATE marketplace_ai_ci NOT NULL,
	sources JSONB NOT NULL,
	evidence_refs JSONB NOT NULL,
	degraded BOOLEAN NOT NULL,
	expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_agent_message_request UNIQUE (conversation_id, request_id),
	CONSTRAINT uq_agent_message_position UNIQUE (conversation_id, position)
)""",
    ),
    (
        "application_domain",
        r"""CREATE TABLE application_domain (
	id SERIAL NOT NULL,
	name VARCHAR(255) COLLATE marketplace_ai_ci NOT NULL,
	description TEXT COLLATE marketplace_ai_ci NOT NULL,
	application_domain_owner_id INTEGER NOT NULL,
	parent_application_domain_id INTEGER,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id)
)""",
    ),
    (
        "audit_record",
        r"""CREATE TABLE audit_record (
	id SERIAL NOT NULL,
	timestamp TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	actor_kind VARCHAR(16) COLLATE marketplace_ai_ci NOT NULL,
	user_id INTEGER,
	agent_id INTEGER,
	application_id INTEGER,
	operation VARCHAR(16) COLLATE marketplace_ai_ci NOT NULL,
	object_type VARCHAR(100) COLLATE marketplace_ai_ci NOT NULL,
	object_id VARCHAR(255) COLLATE marketplace_ai_ci NOT NULL,
	description TEXT COLLATE marketplace_ai_ci NOT NULL,
	event_id VARCHAR(36) COLLATE marketplace_ai_ci,
	schema_version SMALLINT,
	event_category VARCHAR(16) COLLATE marketplace_ai_ci,
	on_behalf_of_user_id INTEGER,
	credential_id VARCHAR(64) COLLATE marketplace_ai_ci,
	subject_type VARCHAR(32) COLLATE marketplace_ai_ci,
	subject_id VARCHAR(255) COLLATE marketplace_ai_ci,
	changes JSONB,
	event_metadata JSONB,
	request_id VARCHAR(64) COLLATE marketplace_ai_ci,
	correlation_id VARCHAR(64) COLLATE marketplace_ai_ci,
	transaction_id VARCHAR(36) COLLATE marketplace_ai_ci,
	operation_id VARCHAR(64) COLLATE marketplace_ai_ci,
	sequence_no INTEGER,
	source VARCHAR(16) COLLATE marketplace_ai_ci,
	outcome VARCHAR(16) COLLATE marketplace_ai_ci,
	data_domain_id INTEGER,
	application_domain_id INTEGER,
	actor_id VARCHAR(64) COLLATE marketplace_ai_ci,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_audit_record_event_id UNIQUE (event_id),
	CONSTRAINT ck_audit_record_v2_complete CHECK (schema_version IS NULL OR schema_version < 2 OR (event_id IS NOT NULL AND event_category IS NOT NULL AND outcome IS NOT NULL AND (event_category = 'security' OR (subject_type IS NOT NULL AND subject_id IS NOT NULL)))),
	CONSTRAINT ck_audit_record_subject_type CHECK (subject_type IS NULL OR subject_type IN ('user', 'data_domain', 'application_domain', 'data_product', 'use_case', 'data_use_contract', 'business_term', 'glossary', 'data_asset', 'critical_data_element', 'data_issue', 'data_quality', 'classification', 'tag')),
	CONSTRAINT ck_audit_record_event_category CHECK (event_category IS NULL OR event_category IN ('mutation', 'business', 'security', 'operational')),
	CONSTRAINT ck_audit_record_outcome CHECK (outcome IS NULL OR outcome IN ('success', 'failure', 'denied')),
	CONSTRAINT ck_audit_record_source CHECK (source IS NULL OR source IN ('api', 'mcp', 'import', 'worker', 'system', 'assistant'))
)""",
    ),
    (
        "audit_record_subject",
        r"""CREATE TABLE audit_record_subject (
	id SERIAL NOT NULL,
	audit_record_id INTEGER NOT NULL,
	subject_type VARCHAR(32) COLLATE marketplace_ai_ci NOT NULL,
	subject_id VARCHAR(255) COLLATE marketplace_ai_ci NOT NULL,
	relationship VARCHAR(16) COLLATE marketplace_ai_ci NOT NULL,
	primary_audit_record_id INTEGER GENERATED ALWAYS AS (CASE WHEN relationship = 'primary' THEN audit_record_id ELSE NULL END) STORED,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_audit_record_subject_member UNIQUE (audit_record_id, subject_type, subject_id),
	CONSTRAINT uq_audit_record_subject_primary UNIQUE (primary_audit_record_id),
	CONSTRAINT ck_audit_record_subject_link_type CHECK (subject_type IN ('user', 'data_domain', 'application_domain', 'data_product', 'use_case', 'data_use_contract', 'business_term', 'glossary', 'data_asset', 'critical_data_element', 'data_issue', 'data_quality', 'classification', 'tag')),
	CONSTRAINT ck_audit_record_subject_link_relationship CHECK (relationship IN ('primary', 'related', 'affected'))
)""",
    ),
    (
        "branding_asset",
        r"""CREATE TABLE branding_asset (
	id VARCHAR(32) COLLATE marketplace_ai_ci NOT NULL,
	kind VARCHAR(16) COLLATE marketplace_ai_ci NOT NULL,
	activated_at TIMESTAMP WITHOUT TIME ZONE,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id)
)""",
    ),
    (
        "branding_profile",
        r"""CREATE TABLE branding_profile (
	id SERIAL NOT NULL,
	values JSONB NOT NULL,
	revision INTEGER NOT NULL,
	updated_by INTEGER,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id)
)""",
    ),
    (
        "domain",
        r"""CREATE TABLE domain (
	id SERIAL NOT NULL,
	name VARCHAR(255) COLLATE marketplace_ai_ci NOT NULL,
	description TEXT COLLATE marketplace_ai_ci NOT NULL,
	functional_owner_id INTEGER NOT NULL,
	icon VARCHAR(64) COLLATE marketplace_ai_ci,
	parent_domain_id INTEGER,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id)
)""",
    ),
    (
        "external_agent",
        r"""CREATE TABLE external_agent (
	id SERIAL NOT NULL,
	client_type external_client_kind DEFAULT 'external_agent' NOT NULL,
	deleted_at TIMESTAMP WITHOUT TIME ZONE,
	name VARCHAR(255) COLLATE marketplace_ai_ci NOT NULL,
	description TEXT COLLATE marketplace_ai_ci NOT NULL,
	domain_id INTEGER,
	domain_role VARCHAR(32) COLLATE marketplace_ai_ci NOT NULL,
	enabled BOOLEAN NOT NULL,
	permissions JSONB NOT NULL,
	created_by_id INTEGER,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id)
)""",
    ),
    (
        "external_agent_token",
        r"""CREATE TABLE external_agent_token (
	id SERIAL NOT NULL,
	agent_id INTEGER,
	name VARCHAR(255) COLLATE marketplace_ai_ci NOT NULL,
	description TEXT COLLATE marketplace_ai_ci NOT NULL,
	token_hash VARCHAR(64) COLLATE marketplace_ai_ci NOT NULL,
	token_prefix VARCHAR(16) COLLATE marketplace_ai_ci NOT NULL,
	created_by_id INTEGER NOT NULL,
	expires_at TIMESTAMP WITHOUT TIME ZONE,
	revoked_at TIMESTAMP WITHOUT TIME ZONE,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (token_hash)
)""",
    ),
    (
        "marketplace_activity",
        r"""CREATE TABLE marketplace_activity (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	entity_type marketplace_activity_entity_type NOT NULL,
	entity_id INTEGER NOT NULL,
	event_type marketplace_activity_event_type DEFAULT 'view' NOT NULL,
	timestamp TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id)
)""",
    ),
    (
        "mcp_invocation",
        r"""CREATE TABLE mcp_invocation (
	id SERIAL NOT NULL,
	agent_id INTEGER,
	credential_id INTEGER,
	caller_kind VARCHAR(16) COLLATE marketplace_ai_ci NOT NULL,
	agent_name VARCHAR(255) COLLATE marketplace_ai_ci,
	username VARCHAR(255) COLLATE marketplace_ai_ci,
	email VARCHAR(255) COLLATE marketplace_ai_ci,
	domain_id INTEGER,
	tool_name VARCHAR(100) COLLATE marketplace_ai_ci NOT NULL,
	action VARCHAR(40) COLLATE marketplace_ai_ci,
	correlation_id VARCHAR(64) COLLATE marketplace_ai_ci NOT NULL,
	outcome VARCHAR(20) COLLATE marketplace_ai_ci NOT NULL,
	status_code INTEGER NOT NULL,
	duration_ms INTEGER NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id)
)""",
    ),
    (
        "mcp_use_case_request",
        r"""CREATE TABLE mcp_use_case_request (
	caller_kind VARCHAR(16) COLLATE marketplace_ai_ci NOT NULL,
	caller_id INTEGER NOT NULL,
	request_hash VARCHAR(64) COLLATE marketplace_ai_ci NOT NULL,
	payload_hash VARCHAR(64) COLLATE marketplace_ai_ci NOT NULL,
	use_case_id INTEGER NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (caller_kind, caller_id, request_hash)
)""",
    ),
    (
        "oidc_flow",
        r"""CREATE TABLE oidc_flow (
	token_hash VARCHAR(64) COLLATE marketplace_ai_ci NOT NULL,
	payload TEXT COLLATE marketplace_ai_ci NOT NULL,
	expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (token_hash)
)""",
    ),
    (
        "user_application_domain_responsibility",
        r"""CREATE TABLE user_application_domain_responsibility (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	application_domain_id INTEGER NOT NULL,
	role application_domain_responsibility_role NOT NULL,
	created_by_user_id INTEGER,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_user_app_domain_responsibility UNIQUE (user_id, application_domain_id, role)
)""",
    ),
    (
        "user_domain_responsibility",
        r"""CREATE TABLE user_domain_responsibility (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	domain_id INTEGER NOT NULL,
	role user_domain_responsibility_role NOT NULL,
	created_by_user_id INTEGER,
	created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT (clock_timestamp() AT TIME ZONE 'UTC') NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_user_domain_responsibility UNIQUE (user_id, domain_id, role)
)""",
    ),
    (
        "users",
        r"""CREATE TABLE users (
    id SERIAL NOT NULL,
    username character varying(255) NOT NULL COLLATE marketplace_ai_ci,
    firstname character varying(255) DEFAULT ''::character varying NOT NULL COLLATE marketplace_ai_ci,
    lastname character varying(255) DEFAULT ''::character varying NOT NULL COLLATE marketplace_ai_ci,
    password character varying(255) NOT NULL COLLATE marketplace_ai_ci,
    email character varying(255) NOT NULL COLLATE marketplace_ai_ci,
    role user_role DEFAULT 'guest'::user_role NOT NULL,
    session_version integer DEFAULT 0 NOT NULL,
    is_disabled boolean DEFAULT false NOT NULL,
    identity_provider character varying(32) COLLATE marketplace_ai_ci,
    external_tenant_id character varying(36) COLLATE marketplace_ai_ci,
    external_subject_id character varying(255) COLLATE marketplace_ai_ci,
    display_name character varying(255) COLLATE marketplace_ai_ci,
    last_login_at timestamp without time zone,
    created_at timestamp without time zone DEFAULT (clock_timestamp() AT TIME ZONE 'UTC'::text) NOT NULL,
    updated_at timestamp without time zone DEFAULT (clock_timestamp() AT TIME ZONE 'UTC'::text) NOT NULL,
    start_domain_id integer,
    CONSTRAINT uq_users_external_identity UNIQUE (identity_provider, external_tenant_id, external_subject_id),
    CONSTRAINT uq_users_username UNIQUE (username),
    CONSTRAINT users_pkey PRIMARY KEY (id)
)""",
    ),
)

INDEXES = (
    r"""CREATE INDEX ix_agent_conversation_owner_id ON agent_conversation (owner_id)""",
    r"""CREATE INDEX ix_agent_generation_lease_expires_at ON agent_generation_lease (expires_at)""",
    r"""CREATE INDEX ix_agent_generation_lease_principal_id ON agent_generation_lease (principal_id)""",
    r"""CREATE INDEX ix_agent_message_conversation_id ON agent_message (conversation_id)""",
    r"""CREATE INDEX ix_application_domain_application_domain_owner_id ON application_domain (application_domain_owner_id)""",
    r"""CREATE INDEX ix_application_domain_parent_application_domain_id ON application_domain (parent_application_domain_id)""",
    r"""CREATE INDEX ix_audit_record_agent_id ON audit_record (agent_id)""",
    r"""CREATE INDEX ix_audit_record_application_domain ON audit_record (application_domain_id, timestamp)""",
    r"""CREATE INDEX ix_audit_record_application_id ON audit_record (application_id)""",
    r"""CREATE INDEX ix_audit_record_correlation_id ON audit_record (correlation_id)""",
    r"""CREATE INDEX ix_audit_record_data_domain ON audit_record (data_domain_id, timestamp)""",
    r"""CREATE INDEX ix_audit_record_object ON audit_record (object_type, object_id)""",
    r"""CREATE INDEX ix_audit_record_operation_id ON audit_record (operation_id)""",
    r"""CREATE INDEX ix_audit_record_subject ON audit_record (subject_type, subject_id, timestamp)""",
    r"""CREATE INDEX ix_audit_record_subject_lookup ON audit_record_subject (subject_type, subject_id, audit_record_id)""",
    r"""CREATE INDEX ix_audit_record_timestamp ON audit_record (timestamp)""",
    r"""CREATE INDEX ix_audit_record_transaction ON audit_record (transaction_id, sequence_no)""",
    r"""CREATE INDEX ix_audit_record_user_id ON audit_record (user_id)""",
    r"""CREATE INDEX ix_domain_functional_owner_id ON domain (functional_owner_id)""",
    r"""CREATE INDEX ix_domain_parent_domain_id ON domain (parent_domain_id)""",
    r"""CREATE INDEX ix_external_agent_client_type ON external_agent (client_type)""",
    r"""CREATE INDEX ix_external_agent_domain_id ON external_agent (domain_id)""",
    r"""CREATE INDEX ix_external_agent_token_agent_id ON external_agent_token (agent_id)""",
    r"""CREATE INDEX ix_external_agent_token_created_by_id ON external_agent_token (created_by_id)""",
    r"""CREATE INDEX ix_marketplace_activity_entity ON marketplace_activity (entity_type, entity_id)""",
    r"""CREATE INDEX ix_marketplace_activity_user_id ON marketplace_activity (user_id)""",
    r"""CREATE INDEX ix_mcp_invocation_agent_id ON mcp_invocation (agent_id)""",
    r"""CREATE INDEX ix_mcp_invocation_correlation_id ON mcp_invocation (correlation_id)""",
    r"""CREATE INDEX ix_mcp_invocation_created_at ON mcp_invocation (created_at)""",
    r"""CREATE INDEX ix_oidc_flow_expires_at ON oidc_flow (expires_at)""",
    r"""CREATE INDEX ix_user_app_domain_resp_domain_role ON user_application_domain_responsibility (application_domain_id, role)""",
    r"""CREATE INDEX ix_user_application_domain_responsibility_application_domain_id ON user_application_domain_responsibility (application_domain_id)""",
    r"""CREATE INDEX ix_user_application_domain_responsibility_created_by_user_id ON user_application_domain_responsibility (created_by_user_id)""",
    r"""CREATE INDEX ix_user_application_domain_responsibility_user_id ON user_application_domain_responsibility (user_id)""",
    r"""CREATE INDEX ix_user_domain_responsibility_created_by_user_id ON user_domain_responsibility (created_by_user_id)""",
    r"""CREATE INDEX ix_user_domain_responsibility_domain_id ON user_domain_responsibility (domain_id)""",
    r"""CREATE INDEX ix_user_domain_responsibility_domain_role ON user_domain_responsibility (domain_id, role)""",
    r"""CREATE INDEX ix_user_domain_responsibility_user_id ON user_domain_responsibility (user_id)""",
)


def upgrade() -> None:
    # Build tables before cross-feature relationships are attached.
    require_new_catalogue()
    install_foundations()
    for _name, definition in ENUMS:
        execute(definition)
    for name, definition in TABLES:
        execute(definition)
        install_timestamp_trigger(name)
    for definition in INDEXES:
        execute(definition)


def downgrade() -> None:
    # Do not destroy retained catalogue, identity or audit evidence.
    require_empty_business_data()
    for name, _definition in reversed(TABLES):
        op.drop_table(name)
    for name, _definition in reversed(ENUMS):
        execute(f'DROP TYPE "{name}"')
    remove_foundations()

"""Safe admin status contracts exclude paths, credentials and raw provider exceptions."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SemanticServiceStatus(BaseModel):
    # Indexing reports worker liveness; embedding reports configuration and local artifact availability.
    state: Literal[
        "running",
        "stopped",
        "starting",
        "unavailable",
        "failed",
        "configured",
        "not_configured",
    ]
    live: bool
    can_start: bool
    detail: str


class SemanticIndexStatistics(BaseModel):
    # Core/context representations count as one indexed item within the active model.
    data_products: int
    use_cases: int
    business_terms: int
    data_issues: int
    pending_jobs: int
    processing_jobs: int
    failed_jobs: int


class SemanticServicesStatus(BaseModel):
    # Model availability is shared configuration; allocation belongs to each Python process.
    checked_at: datetime
    embedding: SemanticServiceStatus
    indexing: SemanticServiceStatus
    # Lets the settings page name the provider and describe where it runs.
    embedding_backend: Literal["qwen3_local", "azure_openai"]
    embedding_loaded_in_api: bool
    statistics: SemanticIndexStatistics
    active_model: str | None
    model_revision: str | None
    active_workers: int
    last_heartbeat_at: datetime | None
    vector_store_ready: bool


class SemanticConfiguredModel(BaseModel):
    """Only allow-listed, non-secret deployment metadata crosses the browser boundary."""

    configuration_id: str
    provider: str
    deployment_name: str
    model_revision: str
    embedding_dimensions: int


class SemanticSetupStatus(BaseModel):
    """Setup is reconstructed from deployment configuration, registry and actual health."""

    state: Literal["NOT_CONFIGURED", "MODEL_AVAILABLE", "PREPARED", "STARTING", "READY"]
    available_models: list[SemanticConfiguredModel]
    active_model_id: int | None
    active_model_name: str | None
    requires_model_switch: bool
    vector_store_ready: bool
    worker_ready: bool
    detail: str


class SemanticPrepareRequest(BaseModel):
    """The client selects an identity, not provider settings or credentials."""

    model_config = ConfigDict(extra="forbid")
    configuration_id: str = Field(min_length=1, max_length=64)
    confirm_model_switch: bool = False

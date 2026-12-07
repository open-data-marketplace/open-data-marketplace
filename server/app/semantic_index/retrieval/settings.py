import os
from functools import lru_cache
from pathlib import Path
from typing import Self

from dotenv import load_dotenv
from pydantic import Field, ValidationError, model_validator

from app.core.environment import environment_value
from app.semantic_index.representations.text import digest

from .errors import Code, RetrievalError
from .schemas import Contract, Mode


class RetrievalSettings(Contract):
    default_mode: Mode = Mode.HYBRID
    default_limit: int = Field(default=10, ge=1, le=50)
    max_limit: int = Field(default=50, ge=1, le=50)
    max_offset: int = Field(default=500, ge=0, le=500)
    max_query_characters: int = Field(default=2000, ge=1, le=2000)
    vector_candidate_limit: int = Field(default=50, ge=1, le=100)
    keyword_candidate_limit: int = Field(default=50, ge=1, le=100)
    keyword_scan_limit: int = Field(
        default=5000,
        ge=1,
        le=10000,
        description="Legacy cap on ranked matching candidates per entity type, not catalogue eligibility.",
    )
    fusion_candidate_limit: int = Field(default=75, ge=1, le=200)
    relationship_seed_limit: int = Field(default=10, ge=1, le=20)
    relationship_candidate_limit: int = Field(default=30, ge=1, le=100)
    relationship_per_seed_limit: int = Field(default=10, ge=1, le=25)
    relationship_depth: int = Field(default=1, ge=0, le=1)
    rrf_k: int = Field(default=60, ge=1, le=1000)
    core_weight: float = Field(default=1, ge=0, le=10)
    context_weight: float = Field(default=1, ge=0, le=10)
    keyword_weight: float = Field(default=1, ge=0, le=10)
    relationship_weight: float = Field(default=0.35, ge=0, le=1)
    exact_name_boost: float = Field(default=0.30, ge=0, le=1)
    exact_synonym_boost: float = Field(default=0.20, ge=0, le=1)
    domain_match_boost: float = Field(default=0.10, ge=0, le=1)
    minimum_final_score: float = Field(default=0, ge=0, le=10)
    timeout_seconds: float = Field(default=5, gt=0, le=60)
    stage_timeout_seconds: float = Field(default=4, gt=0, le=60)
    enable_relationship_expansion: bool = True
    include_drafts_by_default: bool = False
    include_archived_by_default: bool = False

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if not self.default_limit <= self.max_limit <= self.fusion_candidate_limit:
            raise ValueError("inconsistent retrieval limits")
        if self.stage_timeout_seconds > self.timeout_seconds:
            raise ValueError("stage deadline exceeds overall deadline")
        return self

    @property
    def policy_version(self) -> str:
        # Version every server setting affecting candidate selection and scoring.
        return "rrf-v1-" + digest(self.model_dump(mode="json"))[:16]


@lru_cache
def retrieval_settings() -> RetrievalSettings:
    load_dotenv(Path(__file__).resolve().parents[3] / ".env", override=False)
    values = {
        name: os.environ[f"RETRIEVAL_{name.upper()}"]
        for name in RetrievalSettings.model_fields
        if environment_value(f"RETRIEVAL_{name.upper()}")
    }
    try:
        return RetrievalSettings.model_validate(values)
    except ValidationError as error:
        raise RetrievalError(Code.CONFIGURATION) from error

import re
from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, Field, field_validator, model_validator

from src.core.ingest_contract import REQUIRED_INGEST_FIELDS


class CategoryType(str, Enum):

    TUITION_FEES = "tuition_fees"
    HOUSING_COSTS = "housing_costs"
    FACULTY_RESEARCH = "faculty_research"
    STUDENT_LIFE = "student_life"
    ACADEMIC_PROGRAMS = "academic_programs"
    FINANCIAL_AID = "financial_aid"
    ADMISSIONS = "admissions"
    CAMPUS_FACILITIES = "campus_facilities"
    OTHER = "other"

class MediaType(str, Enum):

    TEXT = "text"
    PDF = "pdf"
    AUDIO = "audio"
    VIDEO = "video"

# Bronze contract (#227, #302). The fields every record must have to be
# ingested. Single source of truth: src/core/ingest_contract.py
# REQUIRED_INGEST_FIELDS, which mirrors the Rust constant of the same name in
# kafka-delta-ingest/src/main.rs (tests/unit/test_bronze_schema_contract.py and
# test_ingest_field_contract.py fail if they diverge). Everything else is
# bronze-optional: a page without an extractable title or publication date is
# still crawl data. Silver/analytics consumers that need publication_date must
# filter or backfill it there.
BRONZE_REQUIRED_FIELDS: tuple[str, ...] = REQUIRED_INGEST_FIELDS


class BaseRecordSchema(BaseModel):
    """Bronze record. Required fields == BRONZE_REQUIRED_FIELDS."""

    url: str = Field(..., min_length=1, description="Source webpage URL")
    source_url: str | None = Field(None, min_length=1, description="Original webpage URL (defaults to url)")
    media_url: str | None = Field(None, description="PDF/Audio/Video file link")
    media_type: MediaType = Field(default=MediaType.TEXT, description="Type of media")

    title: str | None = Field(None, min_length=1, max_length=500, description="Page/document title")
    content: str | None = Field(None, description="Extracted text content")

    # Optional on bronze (#302): many pages have no extractable date. Ordering
    # falls back to scraped_at_utc (the Delta `date` partition is derived from it).
    publication_date: datetime | None = Field(None, description="ISO 8601 compliant publication date")

    tuition_cost: float | None = Field(None, ge=0.0, description="Annual tuition cost in USD")
    housing_cost: float | None = Field(None, ge=0.0, description="Annual housing cost in USD")
    fees_cost: float | None = Field(None, ge=0.0, description="Additional fees in USD")
    total_cost: float | None = Field(None, ge=0.0, description="Total annual cost in USD")

    category_final: CategoryType | None = Field(None, description="Final ZSC category")
    category_confidence: float | None = Field(None, ge=0.0, le=1.0, description="ZSC confidence score [0.0, 1.0]")

    entity_id: str | None = Field(None, description="Unique entity identifier")

    validation_status: bool = Field(default=False, description="Confirms successful validation")

    scraped_at_utc: datetime = Field(..., description="Scraping timestamp UTC")
    spider_name: str = Field(..., min_length=1, description="Spider name")
    pipeline_version: str | None = Field(None, description="Pipeline version")

    recency_score: float | None = Field(None, ge=0.0, le=1.0, description="Temporal relevance score [0.0, 1.0]")

    model_config = {
        "json_schema_extra": {
            "example": {
                "url": "https://uconn.edu/tuition",
                "source_url": "https://uconn.edu/tuition",
                "media_url": None,
                "media_type": "text",
                "title": "UConn Tuition and Fees 2024-2025",
                "content": "Annual tuition for in-state students is $18,000...",
                "publication_date": "2024-01-15T00:00:00Z",
                "tuition_cost": 18000.0,
                "housing_cost": 12000.0,
                "fees_cost": 3000.0,
                "total_cost": 33000.0,
                "category_final": "tuition_fees",
                "category_confidence": 0.95,
                "entity_id": "uconn_undergraduate_tuition",
                "validation_status": True,
                "scraped_at_utc": "2024-01-20T10:30:00Z",
                "spider_name": "scout",
                "pipeline_version": "1.0.0",
                "recency_score": 0.99,
            }
        }
    }

    @field_validator("publication_date", mode="before")
    @classmethod
    def parse_publication_date(cls, v):
        if v is None or v == "":
            return None
        if isinstance(v, datetime):
            return v
        if isinstance(v, str):
            if v.endswith("Z"):
                v = v[:-1] + "+00:00"
            return datetime.fromisoformat(v)
        raise ValueError(f"Invalid publication_date format: {v}")

    @field_validator("scraped_at_utc", mode="before")
    @classmethod
    def parse_scraped_at(cls, v):
        if isinstance(v, datetime):
            return v
        if isinstance(v, str):
            if v.endswith("Z"):
                v = v[:-1] + "+00:00"
            return datetime.fromisoformat(v)
        raise ValueError(f"Invalid scraped_at_utc format: {v}")

    @model_validator(mode="after")
    def default_source_url(self):
        if self.source_url is None:
            self.source_url = self.url
        return self

    @model_validator(mode="after")
    def validate_costs(self):
        cost_components = [
            self.tuition_cost or 0.0,
            self.housing_cost or 0.0,
            self.fees_cost or 0.0,
        ]

        if any(c > 0 for c in cost_components):
            calculated_total = sum(cost_components)
            if self.total_cost is None:
                self.total_cost = calculated_total
            else:
                if abs(self.total_cost - calculated_total) > (calculated_total * 0.01):
                    raise ValueError(
                        f"Total cost {self.total_cost} does not match sum of components {calculated_total}"
                    )

        return self

class ValidationFailureRecord(BaseModel):

    url: str = Field(..., description="URL of failed item")
    field_name: str = Field(..., description="Field that failed validation")
    violation_rule: str = Field(..., description="Violated validation rule")
    attempted_value: str | None = Field(None, description="Value that failed (as string)")
    error_message: str = Field(..., description="Full error message")
    spider_name: str = Field(..., description="Spider name")
    failed_at_utc: datetime = Field(default_factory=datetime.utcnow, description="Failure timestamp")
    pipeline_version: str = Field(default="1.0.0", description="Pipeline version")

    model_config = {
        "json_schema_extra": {
            "example": {
                "url": "https://example.com/invalid-cost",
                "field_name": "tuition_cost",
                "violation_rule": "must be non-negative float",
                "attempted_value": "-5000",
                "error_message": "Input should be greater than or equal to 0",
                "spider_name": "scout",
                "failed_at_utc": "2024-01-20T10:35:00Z",
                "pipeline_version": "1.0.0",
            }
        }
    }

class LowConfidenceRecord(BaseModel):

    url: str = Field(..., description="Source URL")
    title: str = Field(..., description="Item title")
    content_preview: str = Field(..., max_length=500, description="Content preview")
    predicted_category: CategoryType = Field(..., description="Predicted category")
    confidence_score: float = Field(..., ge=0.0, le=1.0, description="Confidence score")
    threshold: float = Field(..., ge=0.0, le=1.0, description="Required threshold")
    needs_review: bool = Field(default=True, description="Needs human review")
    created_at_utc: datetime = Field(default_factory=datetime.utcnow, description="Creation timestamp")

    model_config = {
        "json_schema_extra": {
            "example": {
                "url": "https://example.com/ambiguous",
                "title": "Student Resources and Financial Information",
                "content_preview": "Various resources for students including...",
                "predicted_category": "student_life",
                "confidence_score": 0.72,
                "threshold": 0.85,
                "needs_review": True,
                "created_at_utc": "2024-01-20T10:40:00Z",
            }
        }
    }


class TombstoneRecord(BaseModel):
    """Retraction of one URL (#417): every lake row with this ``url_hash`` is marked deleted.

    ``LakehouseManager.tombstone_urls`` stores it as ``is_deleted=true``,
    ``deleted_at`` (ISO-8601, UTC) and ``deleted_reason`` (from ``reason``). The
    rows stay in the table; consumers filter them out (docs/contracts/README.md).
    """

    url_hash: str = Field(..., description="url_hash of the retracted URL: 16-64 hex characters")
    deleted_at: datetime = Field(default_factory=lambda: datetime.now(UTC), description="Retraction time (UTC)")
    reason: str = Field(
        ..., min_length=1, max_length=500, description="Why it was retracted, e.g. takedown or robots_disallowed"
    )

    @field_validator("url_hash")
    @classmethod
    def normalise_url_hash(cls, v: str) -> str:
        value = v.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{16,64}", value):
            raise ValueError("url_hash must be 16-64 hexadecimal characters")
        return value

    @field_validator("deleted_at")
    @classmethod
    def deleted_at_utc(cls, v: datetime) -> datetime:
        return v.replace(tzinfo=UTC) if v.tzinfo is None else v.astimezone(UTC)
# Kafka Schema Registry stub for scraped-item contracts (#654).
# This is not the Delta SCHEMA_REGISTRY in src/core/schemas.py. The optional
# Compose profile `schema-registry` is a Confluent-compatible server; this map
# is the id the producer publishes and the ingestor accepts without calling it.
SCRAPED_ITEM_SCHEMA_SUBJECT = "scraped-items-value"
SCRAPED_ITEM_SCHEMA_ID = 1
SCHEMA_ID_HEADER = "schema_id"
# id -> Confluent subject. Stands in for GET /schemas/ids/{id}.
SCRAPED_ITEM_SCHEMA_REGISTRY: dict[int, str] = {
    SCRAPED_ITEM_SCHEMA_ID: SCRAPED_ITEM_SCHEMA_SUBJECT,
}


class UnknownSchemaId(ValueError):
    """A present schema id is not the published scraped-item id."""


def _parse_schema_id(schema_id: int | str | bytes) -> int:
    """Decimal id only. `+1`, whitespace, and non-ascii are not published ids."""
    if isinstance(schema_id, bool) or not isinstance(schema_id, (int, str, bytes)):
        raise UnknownSchemaId(f"schema id {schema_id!r} is not published")
    if isinstance(schema_id, int):
        return schema_id
    if isinstance(schema_id, bytes):
        try:
            text = schema_id.decode("ascii")
        except UnicodeDecodeError as exc:
            raise UnknownSchemaId(f"schema id {schema_id!r} is not published") from exc
    else:
        text = schema_id
    body = text[1:] if text.startswith("-") else text
    if not body.isascii() or not body.isdigit():
        raise UnknownSchemaId(f"schema id {schema_id!r} is not published")
    return int(text)


def schema_id_headers(schema_id: int = SCRAPED_ITEM_SCHEMA_ID) -> list[tuple[str, str | bytes | None]]:
    """Header carrying the published JSON schema id for one scraped-item message."""
    parsed = _parse_schema_id(schema_id)
    if parsed not in SCRAPED_ITEM_SCHEMA_REGISTRY:
        raise UnknownSchemaId(f"schema id {parsed} is not published")
    return [(SCHEMA_ID_HEADER, str(parsed).encode("ascii"))]


def accept_schema_id(schema_id: int | str | bytes | None) -> int:
    """Missing id is a pre-stub message and is accepted. Any other id must be published."""
    if schema_id is None:
        return SCRAPED_ITEM_SCHEMA_ID
    parsed = _parse_schema_id(schema_id)
    if parsed not in SCRAPED_ITEM_SCHEMA_REGISTRY:
        raise UnknownSchemaId(f"schema id {parsed} is not published for {SCRAPED_ITEM_SCHEMA_SUBJECT}")
    return parsed

"""PDF evidence. Page numbers are one-based. Coordinates are never inferred targets."""
from pydantic import Field
from typing import Literal
from ..models import Model, Report, VERSION


class Location(Model):
    page_number: int
    bbox: list[float]
    view_bbox: list[float]


class Span(Location):
    text: str


class Detail(Model):
    detail_id: str
    title: str
    location: Span


class Callout(Model):
    reference_id: str
    source_sheet: str
    target_sheet: str
    target_detail: str
    raw_callout: str
    location: Span


class Mark(Model):
    page_number: int
    ordinal: int
    subtype: str
    contents: str
    review_candidate: bool
    bbox: list[float] | None
    view_bbox: list[float] | None
    target_bbox: list[float] | None
    leader_tip: list[float] | None
    callout_line: list[float]
    quad_points: list[float]
    ink_paths: list[list[float]]


class Elevation(Model):
    head_shape: Literal["circle","rectangle"] = "circle"
    contrast_normalized: bool = False
    compact_method: Literal["geometry","vision"] | None = None
    visual_score: float | None = Field(default=None,ge=0,le=1)
    direction: Literal["up","down","left","right"]
    head_box: list[float]
    detail_box: list[float]
    sheet_box: list[float]
    rim: float = Field(ge=0,le=1)
    flanks: float = Field(ge=0,le=1)
    fill: float | None = Field(ge=0,le=1)
    outside: float = Field(ge=0,le=1)


class Symbol(Location):
    elevation: Elevation | None = None
    upper: str
    lower: str
    score: float
    patch_score: float | None = None
    patch_exclusion: str | None = None
    reviewed: bool = False
    geometry_ok: bool
    accepted: bool
    reference_id: str | None = None
    review_reason: str | None = None


class Page(Model):
    symbols: list[Symbol] = Field(default_factory=list)
    sheet_method: str | None = None
    page_number: int
    cropbox: list[float]
    mediabox: list[float]
    rotation: int
    user_unit: float
    lines: list[Span]
    sheet_candidates: list[Span]
    sheet_id: str | None
    title: str
    revision: str
    details: list[Detail]
    annotations: list[Mark]
    unresolved: list[Span]
    warnings: list[str]


class Extraction(Model):
    symbol_model: str | None = None
    symbol_threshold: float | None = None
    schema_version: str = "pdf-0.6.0"
    review_actions: dict[str,str] = Field(default_factory=dict)
    review_digest: str | None = None
    second_look: bool = False
    elevations: bool = False
    tool_version: str = Field(default_factory=lambda: VERSION)
    file: str
    sha256: str
    units: str = "PDF default user space before rotation, 1 unit = UserUnit / 72 inch"
    view_units: str = "Normalized rotated CropBox, top-left origin, x right and y down"
    pages: list[Page]
    references: list[Callout]


class Correction(Model):
    reference_id: str
    original: str
    corrected: str
    reason: str


class ReviewEdits(Model):
    sha256: str
    changes: list[Correction]


class PDFContext(Model):
    symbol_model: str | None = None
    symbol_threshold: float | None = None
    symbol_reviews: list[Symbol] = Field(default_factory=list)
    file: str
    sha256: str
    pages_total: int
    pages_with_text: int
    pages_identified: int
    review_candidates: int
    register_requested: bool
    requested_indexes: list[str]
    locations: dict[str, Span]
    sheet_pages: dict[str, list[int]]
    page_warnings: dict[str, list[str]]
    corrections: list[Correction]


class PDFReport(Report):
    pdf: PDFContext
    scope: str = "Explicit callouts in visible PDF text within the supported grammar only."

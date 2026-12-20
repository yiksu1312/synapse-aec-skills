from importlib.metadata import version
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

VERSION = version("synapse-aec")
Status = Literal["PASS", "FAIL", "UNKNOWN"]
Rule = Literal[
    "REF_FOUND", "DETAIL_MISSING", "SHEET_MISSING", "INDEX_INCOMPLETE",
    "REGISTER_INCOMPLETE", "SOURCE_UNRESOLVED", "AMBIGUOUS_SHEET",
    "AMBIGUOUS_DETAIL", "CALLOUT_CONFLICT", "CALLOUT_UNRESOLVED",
]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class FileInfo(Model):
    file: str
    sha256: str
    rows: int


class Sheet(Model):
    line: int
    sheet_id: str
    title: str
    revision: str
    detail_index_complete: bool
    raw: dict[str, str]


class Detail(Model):
    line: int
    sheet_id: str
    detail_id: str
    title: str
    raw: dict[str, str]


class RawReference(Model):
    reference_id: str
    source_sheet: str
    target_sheet: str
    target_detail: str
    raw_callout: str


class Reference(RawReference):
    line: int
    raw: RawReference


class References(Model):
    info: FileInfo
    rows: list[Reference]


class Duplicate(Model):
    sheet_id: str
    detail_id: str | None = None
    lines: list[int]


class Metadata(Model):
    schema_version: Literal["0.1"] = "0.1"
    tool_version: str = Field(default_factory=lambda: VERSION)
    inputs: dict[str, FileInfo]
    complete_register: bool
    duplicates: list[Duplicate]


class Register(Metadata):
    sheets: list[Sheet]
    details: list[Detail]


class Evidence(Model):
    file: str
    field: str
    line: int | None = None
    lines: list[int] = Field(default_factory=list)


class Finding(Reference):
    schema_version: Literal["0.1"] = "0.1"
    status: Status
    code: Rule
    evidence: list[Evidence]
    observed_detail_ids: list[str]
    target_detail_index_complete: bool | None
    source_revision: str | None
    target_revision: str | None
    source_title: str | None = None
    target_title: str | None = None
    recommendation: str
    requires_human_review: bool


class Report(Metadata):
    scope: str = "Reference existence in the supplied tables for one issue only."
    summary: dict[Status, int]
    results: list[Finding]
    warnings: list[str]

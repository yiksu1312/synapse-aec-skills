import csv
import hashlib
import io
import re
from pathlib import Path

from ..models import Detail, FileInfo, RawReference, Reference, References, Register, Sheet
from ..registry import Index, has_identifier, sheet_key


class InputError(ValueError):
    """A table cannot be used for checking."""


def _read(path: Path, fields: str):
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise InputError(f"{path.name}:1: cannot read input ({exc.strerror})") from exc
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        line = 1 + len(re.findall(rb"\r\n|\r|\n", exc.object[:exc.start]))
        raise InputError(f"{path.name}:{line}: expected UTF-8") from exc
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    rows = []
    line = 1
    try:
        header = next(reader, [])
        missing = set(fields.split()) - set(header)
        if missing:
            raise InputError(f"{path.name}:1: missing columns {', '.join(sorted(missing))}")
        if len(header) != len(set(header)) or "" in header:
            raise InputError(f"{path.name}:1: duplicate or empty header")
        while True:
            line = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                break
            if not values:
                continue
            if len(values) != len(header) or any("\x00" in v for v in values):
                raise InputError(f"{path.name}:{line}: invalid record or column count")
            row = dict(zip(header, values))
            rows.append((line, {k: row[k] for k in fields.split()}))
    except csv.Error as exc:
        raise InputError(f"{path.name}:{line}: malformed CSV ({exc})") from exc
    info = FileInfo(file=path.name, sha256=hashlib.sha256(data).hexdigest(), rows=len(rows))
    return info, rows


def load_register(sheets: str | Path, details: str | Path, *,
                  complete_register: bool = False) -> Register:
    si, rows = _read(Path(sheets), "sheet_id title revision detail_index_complete")
    sheet_rows = []
    for n, raw in rows:
        key = sheet_key(raw["sheet_id"])
        flag = raw["detail_index_complete"].strip().lower()
        if not has_identifier(key):
            raise InputError(f"{si.file}:{n}: invalid sheet_id")
        if flag not in {"true", "false"}:
            raise InputError(f"{si.file}:{n}: detail_index_complete must be true or false")
        sheet_rows.append(Sheet(line=n, sheet_id=key, title=raw["title"], raw=raw,
                                revision=raw["revision"].strip(), detail_index_complete=flag == "true"))
    if not sheet_rows:
        raise InputError(f"{si.file}:1: empty drawing register")
    ids = {s.sheet_id for s in sheet_rows}
    di, rows = _read(Path(details), "sheet_id detail_id title")
    detail_rows = []
    for n, raw in rows:
        key = sheet_key(raw["sheet_id"])
        detail = raw["detail_id"].strip()
        if key not in ids:
            raise InputError(f"{di.file}:{n}: sheet_id absent from register")
        if not has_identifier(detail):
            raise InputError(f"{di.file}:{n}: invalid detail_id")
        detail_rows.append(Detail(line=n, sheet_id=key, detail_id=detail,
                                  title=raw["title"], raw=raw))
    return Register(sheets=sheet_rows, details=detail_rows, inputs={"sheets": si, "details": di},
                    complete_register=complete_register,
                    duplicates=Index.build(sheet_rows, detail_rows).duplicates())


def load_references(path: str | Path) -> References:
    info, rows = _read(Path(path), "reference_id source_sheet target_sheet target_detail raw_callout")
    refs = []
    seen = set()
    for line, raw in rows:
        rid = raw["reference_id"].strip()
        if not rid or rid in seen:
            raise InputError(f"{info.file}:{line}: empty or duplicate reference_id")
        seen.add(rid)
        refs.append(Reference(line=line, reference_id=rid, raw=RawReference(**raw),
                              source_sheet=sheet_key(raw["source_sheet"]),
                              target_sheet=sheet_key(raw["target_sheet"]),
                              target_detail=raw["target_detail"].strip(),
                              raw_callout=raw["raw_callout"]))
    return References(info=info, rows=refs)

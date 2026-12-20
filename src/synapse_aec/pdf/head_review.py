"""Audited review export and optional incremental, instance-based local learning."""

import json
import re
from base64 import b64decode, b64encode
from hashlib import sha256
from importlib.resources import files
from pathlib import Path

from ..adapters.csv_input import InputError
from .locator import dependencies
from .reading import AXES, MODEL, chips, read
from .symbols import SHEET


def digest():
    return sha256(files(__package__).joinpath(MODEL).read_bytes()).hexdigest()


def load_json(path):
    try:
        with Path(path).open("rb") as f:
            data = f.read(8_000_001)
        if len(data) > 8_000_000:
            raise ValueError
        obj = json.loads(data)
        if not isinstance(obj, dict):
            raise ValueError
        return obj
    except (ValueError, RecursionError) as exc:
        raise InputError("Expected a JSON object up to 8 MB.") from exc


def fields_ok(v):
    return (
        isinstance(v, dict)
        and set(v) == {"sheet", *AXES}
        and all(isinstance(s, str) for s in v.values())
        and SHEET.fullmatch(v["sheet"])
        and any(v[k] for k in AXES)
        and all(re.fullmatch(r"(?:[A-Za-z]?\d{1,4}[A-Za-z]?|[A-Za-z]{1,2})?", v[k]) for k in AXES)
    )


def features(ink, row):
    _, np = dependencies()
    h, w = ink.shape
    a, b, c, d = row["view_bbox"]
    chip = chips(ink, (a + c) * w / 2 - 0.5, (b + d) * h / 2 - 0.5, (c - a) * w / 2, row["shape"])
    vector = np.rint(np.concatenate([chip[0], chip[1].ravel(), chip[2][:900]]) * 255).astype("uint8")
    return chip, vector


def fingerprint(source):
    return sha256(source.encode("utf-8")).hexdigest()


def blocked():
    return set(files(__package__).joinpath("eval-only.txt").read_text().splitlines())


def memory(path):
    _, np = dependencies()
    if not path:
        return [], None
    obj = load_json(path)
    deny = blocked()
    rows = obj.get("items")
    if (
        obj.get("schema") != "head-memory-1"
        or obj.get("reader") != digest()
        or not isinstance(rows, list)
        or not 1 <= len(rows) <= 1000
    ):
        raise InputError("Invalid or incompatible local adapter.")
    vectors = []
    for r in rows:
        if not (
            isinstance(r, dict)
            and r.get("shape") in ("rectangle", "circle")
            and r.get("decision") in ("confirm", "reject")
            and "fields" in r
            and isinstance(r.get("rights"), str)
            and r["rights"].strip()
            and isinstance(r.get("source"), str)
            and fingerprint(r["source"]) not in deny
            and (r["decision"] == "reject" or fields_ok(r.get("fields")))
            and isinstance(r.get("vector"), str)
        ):
            raise InputError("Invalid training entry or evaluation-only document.")
        try:
            v = b64decode(r["vector"], validate=True)
        except ValueError as exc:
            raise InputError("Invalid feature encoding.") from exc
        if len(v) != 2836:
            raise InputError("Wrong feature size.")
        vectors.append(np.frombuffer(v, "uint8"))
    return rows, np.array(vectors, "f")


def suggest(report, ink, strict=False, adapter=None, second_ocr=False, page=None):
    from .alt_reader import alternative, executable

    exe = executable() if second_ocr else None
    _, np = dependencies()
    rows, bank = memory(adapter)
    report.update(
        second_ocr=second_ocr,
        schema_version="head-locations-2",
        reader_sha256=digest(),
        strict=strict,
        adapter_sha256=sha256(Path(adapter).read_bytes()).hexdigest() if adapter else None,
        suppressed=[],
    )
    if page is not None:
        from .glyphs import MODEL as glyph_model, read_pdf
        report.update(schema_version="head-locations-3",adaptive=True,
            glyph_sha256=sha256(files(__package__).joinpath(glyph_model).read_bytes()).hexdigest(),
            local_dpi=432)
    kept = []
    for row in report["heads"]:
        chip, v = features(ink, row)
        values, min_score, gate = read(chip)
        row.update(suggestion=values, min_score=min_score, gate_score=gate, origin="synthetic_mlp")
        if page is not None:
            a,b,c,d=row["view_bbox"]
            width,height=report["display_points"]
            values,scores=read_pdf(page,(a+c)*width/2,(b+d)*height/2,(c-a)*width/2,row["shape"])
            row.update(suggestion=values,field_scores=scores,origin="variable_glyphs",
                       min_score=min((scores[k] for k,t in values.items() if t),default=0.0))
        keep = gate >= 0.5
        if rows:
            # Require near-identical feature vectors and unanimity among all neighbors.
            dist = np.mean((bank - v) ** 2, axis=1) ** 0.5 / 255
            matches = [rows[i] for i in np.where(dist <= 0.035)[0] if rows[i]["shape"] == row["shape"]]
            if matches and all(
                (m["decision"], m["fields"]) == (matches[0]["decision"], matches[0]["fields"])
                for m in matches
            ):
                row.update(origin="local_neighbor", min_score=None)
                keep = matches[0]["decision"] == "confirm"
                if keep:
                    row["suggestion"] = matches[0]["fields"]
        row["filter_pass"] = keep
        if exe and (keep or not strict):
            a, b, c, d = row["view_bbox"]
            h, w = ink.shape
            row["alternative_sheet"] = alternative(
                ink, (a + c) * w / 2 - 0.5, (b + d) * h / 2 - 0.5, (c - a) * w / 2, row["shape"], exe
            )
        (kept if keep or not strict else report["suppressed"]).append(row)
    report["heads"] = kept


def feedback(pdf, review, rights=None, adapter=None):
    from .regions import scan

    data = load_json(review)
    edits = data.pop("edits", {})
    marks = data.pop("marks", {})
    if (
        data.get("schema_version") not in ("head-locations-2","head-locations-3")
        or not isinstance(marks, dict)
        or not isinstance(edits, dict)
        or not isinstance(data.get("region_points"), list)
        or any(type(data.get(k)) is not bool for k in ("second_ocr", "strict", "corner_search"))
    ):
        raise InputError("Expected an exported read-heads review.")
    original, ink = scan(
        pdf,
        data.get("page"),
        data["region_points"],
        corners=data.get("corner_search"),
        transcribe=True,adaptive=data["schema_version"]=="head-locations-3",
        strict=data["strict"],
        adapter=adapter,
        second_ocr=data["second_ocr"],
    )
    if original != data:
        raise InputError("Review does not match the PDF, model, adapter or proposals.")
    ids = {r["id"] for r in original["heads"]}
    if not (set(edits) | set(marks)) <= ids or any(
        m not in ("reject", "confirm", "pending") for m in marks.values()
    ):
        raise InputError("Unknown candidate or decision.")
    if rights is not None and (not rights.strip() or len(rights) > 200 or fingerprint(data["sha256"]) in blocked()):
        raise InputError("Training requires a rights record and excludes evaluation-only PDFs.")
    bank, _ = memory(adapter)
    labels = []
    for row in data["heads"]:
        key = row["id"]
        decision = marks.get(key, "pending")
        if decision == "pending":
            continue
        values = edits.get(key, row["suggestion"]) if decision == "confirm" else None
        if decision == "confirm" and not fields_ok(values):
            raise InputError("Confirm a sheet and at least one direction with valid identifiers.")
        entry = dict(
            source=data["sha256"],
            page=data["page"],
            id=key,
            shape=row["shape"],
            view_bbox=row["view_bbox"],
            decision=decision,
            fields=values,
            rights=rights,
            suggested=row["suggestion"],
            reader=digest(),
            parent=data["adapter_sha256"],
        )
        if "glyph_sha256" in data:entry["glyph_sha256"]=data["glyph_sha256"]
        labels.append(entry)
        if rights:
            vector = b64encode(features(ink, row)[1].tobytes()).decode("ascii")
            if any(r["vector"] == vector for r in bank):
                raise InputError("Repeated or conflicting feature. Keep a single reviewed example.")
            bank.append(dict(entry, vector=vector))
    if not labels or len(bank) > 1000:
        raise InputError("Review one or more candidates. Adapter capacity is 1000.")
    outputs = {"labels.jsonl": "".join(json.dumps(r) + "\n" for r in labels)}
    if rights:
        outputs["adapter.json"] = (
            json.dumps(dict(schema="head-memory-1", reader=digest(), items=bank)) + "\n"
        )
    return outputs

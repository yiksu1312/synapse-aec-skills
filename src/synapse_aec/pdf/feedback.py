"""Audited human review for a single immutable PDF extraction."""
from hashlib import sha256
import json
import math
from typing import Literal

from pydantic import Field
from ..adapters.csv_input import InputError
from ..models import Model
from ..registry import sheet_key
from .models import Callout, Extraction, Span
from .geometry import unproject
from .risers import riser_hints
from .symbols import NUMBER, SHEET
from .review import check_pdf


class Decision(Model):
    id: str = Field(pattern=r"^(P\d{3,}-[RSQHE]\d{3,}|M-[a-zA-Z0-9-]{1,60})$")
    action: Literal["confirm","reject","correct","defer","add"]
    note: str = Field(default="",max_length=400)
    value: str | None = Field(default=None,max_length=48)
    page: int | None = None
    box: list[float] | None = None


class Decisions(Model):
    schema_version: Literal["decisions-1"]
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    extraction: str = Field(pattern=r"^[a-f0-9]{64}$")
    items: list[Decision] = Field(max_length=50000)


def fingerprint(doc):
    # Keep decision files for pre-elevation runs usable across the schema extension.
    if not doc.elevations and not any(s.elevation for p in doc.pages for s in p.symbols):
        exclude = {"elevations":True,"pages":{"__all__":{"symbols":{"__all__":{"elevation"}}}}}
        return sha256(doc.model_dump_json(exclude=exclude).encode()).hexdigest()
    legacy={"compact_method","visual_score"}
    if doc.schema_version in {"pdf-0.4.0","pdf-0.5.0"} and all(
            not s.elevation or (s.elevation.compact_method is None and s.elevation.visual_score is None)
            for p in doc.pages for s in p.symbols):
        if doc.schema_version=="pdf-0.4.0" and all(
            not s.elevation or (s.elevation.head_shape=="circle" and not s.elevation.contrast_normalized)
            for p in doc.pages for s in p.symbols):
            legacy.update({"head_shape","contrast_normalized"})
        skip={"elevation":legacy}
        exclude={"pages":{"__all__":{"symbols":{"__all__":skip}}}}
        return sha256(doc.model_dump_json(exclude=exclude).encode()).hexdigest()
    return sha256(doc.model_dump_json().encode()).hexdigest()


def candidates(doc):
    """Keyed review items. Pending evidence stays outside the rule engine."""
    if (not doc.pages or [p.page_number for p in doc.pages]!=list(range(1,len(doc.pages)+1))
            or any(not 1<=r.location.page_number<=len(doc.pages) for r in doc.references)):
        raise InputError("Inconsistent page numbers.")
    refs={r.reference_id:r for r in doc.references}
    if len(refs)!=len(doc.references):
        raise InputError("Duplicate reference ID.")
    pending={}
    for page in doc.pages:
        n=page.page_number
        for i,s in enumerate(page.symbols,1):
            if s.review_reason and not s.accepted:
                key=f"P{n:03d}-Q{i:03d}"
                span=Span(page_number=n,bbox=s.bbox,view_bbox=s.view_bbox,text=f"{s.upper}/{s.lower}")
                pending[key]=(s.upper,s.lower,span,s.review_reason)
        for i,(upper,lower,loc) in enumerate(riser_hints(page),1):
            key=f"P{n:03d}-H{i:03d}"
            if key not in doc.review_actions:
                pending[key]=(upper,lower,loc,"RISER_TEXT")
    for key,(num,sheet,loc,_) in pending.items():
        if key in refs:
            raise InputError("Conflicting evidence IDs.")
        refs[key]=Callout(reference_id=key,source_sheet=doc.pages[loc.page_number-1].sheet_id or "",
                          target_sheet=sheet,target_detail=num,location=loc,raw_callout=loc.text)
    return refs,{key:item[3] for key,item in pending.items()}


def pair(text):
    if not text or text.count("/")!=1:
        raise InputError("Use one detail/sheet pair.")
    number,sheet=text.split("/")
    if (not NUMBER.fullmatch(number) or number=="?" or not SHEET.fullmatch(sheet)
            or sheet!=sheet_key(sheet)):
        raise InputError("Invalid detail/sheet pair. Use a readable detail and uppercase sheet.")
    return number,sheet


def manual(doc,event):
    box=event.box
    if (not event.id.startswith("M-") or not event.page or not 1<=event.page<=len(doc.pages)
            or not box or len(box)!=4 or not all(math.isfinite(v) for v in box)
            or not (0<=box[0]<box[2]<=1 and 0<=box[1]<box[3]<=1)):
        raise InputError("Manual addition requires a unique ID, page and nonempty in-page rectangle.")
    page=doc.pages[event.page-1]
    num,sheet=pair(event.value)
    span=Span(page_number=event.page,text=event.value,view_bbox=box,
              bbox=unproject(box,page.cropbox,page.rotation))
    return Callout(reference_id=event.id,source_sheet=page.sheet_id or "",target_sheet=sheet,
                   target_detail=num,raw_callout=event.value,location=span)


def apply_decisions(doc:Extraction,batch:Decisions,*,training_rights=None,
                    complete_register=False,complete_indexes=()):
    """Rebuild a separate reviewed copy. Never infer coverage or training permission."""
    if doc.review_digest or batch.sha256!=doc.sha256 or batch.extraction!=fingerprint(doc):
        raise InputError("Stale or already reviewed extraction. Use the matching original files.")
    if not batch.items:
        raise InputError("No decisions to apply.")
    if training_rights is not None and not training_rights.strip():
        raise InputError("Provide a nonempty training rights record.")
    refs,pending=candidates(doc)
    active={r.reference_id:r for r in doc.references}
    actions,labels,audit,seen={ },[],[],set()
    added=set()
    for event in batch.items:
        key,mode=event.id,event.action
        if key in seen:
            raise InputError("Duplicate decision.")
        seen.add(key)
        if mode in ("reject","correct","add") and not event.note.strip():
            raise InputError("Give a reason for a rejection, correction or addition.")
        if mode=="add":
            current=manual(doc,event)
            identity=(event.page,tuple(event.box))
            if identity in added or key in refs:
                raise InputError("Duplicate manual addition.")
            added.add(identity)
            before=None
        else:
            if key not in refs or event.box is not None or event.page is not None:
                raise InputError("Unrecognized ID or modified source coordinates.")
            current=refs[key]
            before=current.raw_callout
            if mode=="correct":
                num,sheet=pair(event.value)
                if (current.target_detail,sheet_key(current.target_sheet))==(num,sheet):
                    raise InputError("Use confirm when the pair has not changed.")
                current=current.model_copy(update=dict(target_detail=num,target_sheet=sheet,
                                                       raw_callout=event.value))
            elif event.value is not None:
                raise InputError("Unexpected replacement value.")
            elif mode=="confirm":
                pair(current.target_detail+"/"+sheet_key(current.target_sheet))
        if mode!="defer":
            actions[key]=mode
            if mode=="reject":
                active.pop(key,None)
            else:
                active[key]=current
        after=active[key].raw_callout if key in active else None
        loc=current.location
        audit.append(dict(id=key,action=mode,before=before,after=after,note=event.note,
                          page=loc.page_number,box=loc.view_bbox,origin=pending.get(key)))
        if training_rights and mode!="defer":
            labels.append(dict(source_sha256=doc.sha256,rights_record=training_rights.strip(),
                               page=loc.page_number,box=loc.view_bbox,action=mode,
                               is_reference=mode!="reject",pair=after,id=key))
    digest=sha256(batch.model_dump_json().encode()).hexdigest()
    pages=[]
    for p in doc.pages:
        tags=[]
        for i,s in enumerate(p.symbols,1):
            key=s.reference_id or f"P{p.page_number:03d}-Q{i:03d}"
            if key in actions:
                accepted=key in active
                s=s.model_copy(update=dict(accepted=accepted,reference_id=key if accepted else None,
                                           review_reason=None,reviewed=True))
            tags.append(s)
        flags=set(p.warnings)
        if not any(s.review_reason and s.review_reason!="PATCH_REVIEW" for s in tags):
            flags.discard("SYMBOL_REVIEW_PENDING")
        pages.append(p.model_copy(update=dict(symbols=tags,warnings=sorted(flags))))
    updated=doc.model_copy(update=dict(pages=pages,references=list(active.values()),
                                       review_digest=digest,review_actions=actions))
    out=check_pdf(updated,complete_register=complete_register,complete_indexes=complete_indexes)
    out.files["decisions.json"]=batch.model_dump_json(indent=2)+"\n"
    out.files["audit.json"]=json.dumps(dict(sha256=doc.sha256,extraction=batch.extraction,
                            decision_sha256=digest,events=audit),ensure_ascii=False,indent=2)+"\n"
    out.files["report.md"]=(f"> Reviewed copy · {len(audit)} decisions · See audit.json and original extraction.\n\n"
                             +out.files["report.md"])
    if labels:
        out.files["review-labels.jsonl"]="".join(json.dumps(l,ensure_ascii=False)+"\n" for l in labels)
    return out

import argparse
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

from . import InputError, __version__, check_references, load_references, load_register
from .reports import markdown


def _args(argv):
    parser = argparse.ArgumentParser(prog="synapse-aec", allow_abbrev=False,
                                     description="Check one drawing issue locally.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [("register", "Validate and export the drawing register."),
                            ("check-references", "Write JSON and Markdown findings.")]:
        p = commands.add_parser(name, help=help_text, allow_abbrev=False)
        p.add_argument("--sheets", required=True, type=Path)
        p.add_argument("--details", required=True, type=Path)
        p.add_argument("--complete-register", action="store_true",
                       help="Declare that every sheet in this issue is listed.")
        p.add_argument("--overwrite", action="store_true", help="Replace existing output files.")
        if name == "register":
            p.add_argument("--out", required=True, type=Path)
        else:
            p.add_argument("--references", required=True, type=Path)
            p.add_argument("--previous-report", type=Path, metavar="PATH",
                           help="Compare stable IDs with an earlier check-references report.json from the same project.")
            p.add_argument("--out-dir", required=True, type=Path)
            p.add_argument("--fail-on-findings", action="store_true",
                           help="Exit 3 after writing if any reference has status FAIL.")
    pdf = commands.add_parser("check-pdf", allow_abbrev=False,
                              help="Extract a local PDF and check supported callouts.")
    pdf.add_argument("--elevations",action="store_true",help="Detect circular and rectangular elevation arrows. Enables symbols.")
    pdf.add_argument("--compact",choices=("vision","geometry","off"),default="vision",
                     help="Compact rectangle method with --elevations (default vision).")
    pdf.add_argument("--symbols", action="store_true", help="Inspect split circles and nonstandard sheet labels.")
    pdf.add_argument("--ocr-titles", action="store_true", help="Try local Tesseract on textless title corners.")
    pdf.add_argument("--viewer",action="store_true",help="Write an offline interactive review.html.")
    pdf.add_argument("--second-look",action="store_true",help="Add MLP candidates for review. Enables symbols.")
    pdf.add_argument("--render-width",type=int,default=1900,help="Viewer long edge in pixels, 600 to 3200.")
    pdf.add_argument("--max-mib",type=int,default=64,help="PDF input ceiling, 1 to 256 MiB.")
    pdf.add_argument("--pdf", type=Path, required=True)
    pdf.add_argument("--out-dir", type=Path, required=True, help="New or empty output directory.")
    pdf.add_argument("--complete-register", action="store_true",
                     help="Confirm the extracted sheet list for the whole issue.")
    pdf.add_argument("--complete-index", action="append", default=[], metavar="SHEET",
                     help="Confirm an extracted detail list. Repeat for each verified sheet.")
    pdf.add_argument("--fail-on-findings", action="store_true")
    pdf.add_argument("--corrections", type=Path, help="Apply audited reference transcriptions from JSON.")
    loc=commands.add_parser("locate-heads",allow_abbrev=False,help="Image-only elevation head review on a PDF page.")
    frames=commands.add_parser("frame-candidates",allow_abbrev=False,help="Review-only frame candidates on a PDF page, including deferred boxes.")
    frames.add_argument("--pdf",type=Path,required=True)
    frames.add_argument("--page",type=int,required=True)
    frames.add_argument("--out-dir",type=Path,required=True)
    raster=commands.add_parser("read-raster",allow_abbrev=False,help="Specialist PNG crop only. A/L/S and numeric arms 1-35.")
    raster.add_argument("--png",type=Path,required=True)
    raster.add_argument("--dpi",type=int,choices=(108,144,180),required=True)
    raster.add_argument("--out-dir",type=Path,required=True)
    loc.add_argument("--focus-plus",action="store_true",help="Write experimental priority-plus.json alongside the original focus outputs. Localization only.")
    loc.add_argument("--focus",action="store_true",help="M3.1 review priority, implicit adaptive reading, preserve all proposals.")
    loc.add_argument("--pdf",type=Path,required=True)
    loc.add_argument("--corners",action="store_true",help="Add masked rectangular proposals. More false alarms.")
    loc.add_argument("--page",type=int,required=True)
    loc.add_argument("--region",nargs=4,type=float,metavar=("LEFT","TOP","RIGHT","BOTTOM"))
    loc.add_argument("--out-dir",type=Path,required=True)
    loc.add_argument("--adaptive", action="store_true", help="Variable-length OCR on high-resolution local crops with supplementary frame search.")
    loc.add_argument("--read",action="store_true",help="Suggest printed sheet and detail IDs offline.")
    loc.add_argument("--second-ocr",action="store_true",help="Also show local Tesseract sheet IDs. Implies --read.")
    loc.add_argument("--strict",action="store_true",help="Filter proposals and retain exclusions in JSON. Implies --read.")
    loc.add_argument("--adapter",type=Path,help="Optional local correction memory. Implies --read.")
    learn=commands.add_parser("learn-heads",allow_abbrev=False,help="Replay a visual review and export labels.")
    learn.add_argument("--pdf",type=Path,required=True)
    learn.add_argument("--review",type=Path,required=True)
    learn.add_argument("--adapter",type=Path)
    learn.add_argument("--training-rights",help="Record ID confirming permission. Enables local learning.")
    learn.add_argument("--out-dir",type=Path,required=True)
    views=commands.add_parser("suggest-views",allow_abbrev=False,help="Propose framed detail views for manual review.")
    views.add_argument("--pdf",type=Path,required=True)
    views.add_argument("--extraction",type=Path,required=True)
    views.add_argument("--page",type=int,action="append")
    views.add_argument("--out-dir",type=Path,required=True)
    path=commands.add_parser("trace-path",allow_abbrev=False,help="Follow unique destinations within approved view bounds.")
    path.add_argument("--extraction",type=Path,required=True)
    path.add_argument("--labels",type=Path,help="Single-page labels.jsonl for a confirmed start such as V001.up.")
    path.add_argument("--views",type=Path)
    path.add_argument("--reference",required=True)
    path.add_argument("--out-dir",type=Path,required=True)
    trace = commands.add_parser("trace-references", allow_abbrev=False,
                                help="Find all sources of a detail in a saved extraction.")
    trace.add_argument("--extraction",type=Path,required=True)
    trace.add_argument("--sheet",required=True)
    trace.add_argument("--detail",required=True)
    trace.add_argument("--corrections",type=Path)
    trace.add_argument("--out-dir",type=Path,required=True)
    review=commands.add_parser("apply-review",allow_abbrev=False,help="Validate and replay viewer decisions.")
    review.add_argument("--extraction",type=Path,required=True)
    review.add_argument("--decisions",type=Path,required=True)
    review.add_argument("--out-dir",type=Path,required=True)
    review.add_argument("--complete-register",action="store_true")
    review.add_argument("--complete-index",action="append",default=[])
    review.add_argument("--training-rights",help="Opt into local label export with a rights record ID.")
    links = commands.add_parser("audit-links", allow_abbrev=False,
                                help="Compare stored local PDF jumps to printed pairs.")
    links.add_argument("--check-ink", action="store_true", help="Flag retained references on empty raster regions.")
    links.add_argument("--pdf", type=Path, required=True)
    links.add_argument("--extraction", type=Path, required=True)
    links.add_argument("--out-dir", type=Path, required=True)
    return parser.parse_args(argv)


def _write(outputs: dict[Path, str], inputs: list[Path], overwrite: bool):
    for path in outputs:
        if path.is_symlink() or (path.exists() and any(path.samefile(p) for p in inputs)):
            raise InputError("Refusing to replace an input file or symbolic link.")
        if path.exists() and (not overwrite or not path.is_file()):
            raise FileExistsError(f"Output exists: {path.name}. Choose a new location or --overwrite.")
    for path in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
    if not overwrite:
        created = []
        try:
            with ExitStack() as stack:
                streams = {}
                for path in outputs:
                    streams[path] = stack.enter_context(path.open("xb"))
                    created.append(path)
                for path, stream in streams.items():
                    stream.write(outputs[path].encode("utf-8"))
        except OSError:
            for path in created:
                path.unlink(missing_ok=True)
            raise
        return
    staged = {}
    try:
        for path, content in outputs.items():
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                staged[path] = Path(stream.name)
                stream.write(content.encode("utf-8"))
        for path, tmp in staged.items():
            tmp.replace(path)
    finally:
        for tmp in staged.values():
            tmp.unlink(missing_ok=True)


def _check_pdf(args):
    from .pdf import check_pdf, extract_pdf

    if args.out_dir.exists() and (not args.out_dir.is_dir() or any(args.out_dir.iterdir())):
        raise FileExistsError("Use a new or empty PDF output directory.")
    if args.viewer and args.corrections:
        raise InputError("Build the viewer from the original and use its decision file for changes.")
    if not 1<=args.max_mib<=256:
        raise InputError("Expected --max-mib between 1 and 256.")
    doc = extract_pdf(args.pdf,symbols=args.symbols,ocr_titles=args.ocr_titles,
                      second_look=args.second_look,elevations=args.elevations,compact=args.compact,max_bytes=args.max_mib*1024**2)
    run = check_pdf(doc, complete_register=args.complete_register, complete_indexes=args.complete_index,
                    corrections=args.corrections)
    if args.viewer:
        from .pdf.viewer import render_viewer
        run.files["review.html"]=render_viewer(doc,args.pdf,run.report,args.render_width)
    _write({args.out_dir / k: v for k, v in run.files.items()}, [args.pdf], False)
    print(f"PDF pages {len(doc.pages)} | References {len(doc.references)} | "
          f"Markup candidates {sum(a.review_candidate for p in doc.pages for a in p.annotations)}")
    if run.report is None:
        print("NOT_CHECKED | No unambiguous sheet IDs. Review extraction.json.")
        return 4
    return _summary(run.report, args.fail_on_findings)


def _apply_review(args):
    from .pdf.feedback import Decisions,apply_decisions
    from .pdf.models import Extraction
    if args.out_dir.exists() and (not args.out_dir.is_dir() or any(args.out_dir.iterdir())):
        raise FileExistsError("Use a new or empty output directory.")
    try:
        doc=Extraction.model_validate_json(args.extraction.read_bytes())
        batch=Decisions.model_validate_json(args.decisions.read_bytes())
    except ValueError as exc:
        raise InputError("Invalid extraction or decisions JSON.") from exc
    run=apply_decisions(doc,batch,training_rights=args.training_rights,
                        complete_register=args.complete_register,complete_indexes=args.complete_index)
    _write({args.out_dir/k:v for k,v in run.files.items()},[args.extraction,args.decisions],False)
    print(f"Reviewed decisions {len(batch.items)} | Training labels {'review-labels.jsonl' in run.files}")
    return 4 if run.report is None else _summary(run.report,False)


def _audit_links(args):
    import json
    from .pdf.links import audit_links, link_markdown
    from .pdf.models import Extraction

    if args.out_dir.exists() and (not args.out_dir.is_dir() or any(args.out_dir.iterdir())):
        raise FileExistsError("Use a new or empty output directory.")
    try:
        doc = Extraction.model_validate_json(args.extraction.read_bytes())
    except ValueError as exc:
        raise InputError("Invalid extraction JSON.") from exc
    result = audit_links(doc, args.pdf, check_ink=args.check_ink)
    outputs = {args.out_dir/"links.json": json.dumps(result, indent=2, ensure_ascii=False)+"\n",
               args.out_dir/"links.md": link_markdown(result)}
    _write(outputs, [args.pdf, args.extraction], False)
    print(f"Link records {len(result['links'])} | Possible conflicts {result['summary'].get('POSSIBLE_CONFLICT',0)}")
    return 0


def _trace(args):
    from .pdf.models import Extraction
    from .pdf.trace import trace_markdown, trace_references

    if args.out_dir.exists() and (not args.out_dir.is_dir() or any(args.out_dir.iterdir())):
        raise FileExistsError("Use a new or empty trace output directory.")
    try:
        doc = Extraction.model_validate_json(args.extraction.read_bytes())
    except ValueError as exc:
        raise InputError("Invalid extraction JSON.") from exc
    trace = trace_references(doc,args.sheet,args.detail,corrections=args.corrections)
    _write({args.out_dir/"trace.json":trace.model_dump_json(indent=2)+"\n",
            args.out_dir/"trace.md":trace_markdown(trace)}, [args.extraction],False)
    print(f"Matches {len(trace.matches)} | Same sheet {len(trace.same_sheet)} | Pending {len(trace.pending)} | "
          f"Unidentified pages {len(trace.pages_unidentified)}")
    return 0


def _summary(report, fail):
    print(" | ".join(f"{k} {n}" for k, n in report.summary.items()))
    for warning in report.warnings:
        print("Warning:", warning)
    return 3 if fail and report.summary["FAIL"] else 0


def main(argv=None) -> int:
    args = _args(argv)
    try:
        if args.command == "suggest-views":
            from .pdf.views import suggest_views
            outputs=suggest_views(args.pdf,args.extraction,args.page)
            _write({args.out_dir/k:v for k,v in outputs.items()},[args.extraction,args.pdf],False)
            print("Review proposals in views.html and export views.json.")
            return 0
        if args.command == "trace-path":
            from .pdf.paths import command
            outputs=command(args.extraction,args.reference,args.views,args.labels)
            _write({args.out_dir/k:v for k,v in outputs.items()},[args.extraction],False)
            print("Wrote cross-sheet path for "+args.reference)
            return 0
        if args.command=="frame-candidates":
            from .pdf.frame31 import report as frame_report
            import json
            frames=frame_report(args.pdf,args.page)
            _write({args.out_dir/"frames.json":json.dumps(frames,indent=2)+"\n"},[args.pdf],False)
            print("Review-only frames. No automatic scope approval.")
            return 0
        if args.command=="read-raster":
            import json
            from .pdf.raster31 import image_review
            report=image_review(args.png,args.dpi)
            _write({args.out_dir/"raster.json":json.dumps(report,indent=2)+"\n"},[args.png],False)
            print(report["warning"])
            return 0
        if args.command == "learn-heads":
            from .pdf.head_review import feedback
            from .pdf.head_review import load_json
            data=load_json(args.review)
            if data.get('schema_version')=='head-locations-4':
                from .pdf.focus import export
                if args.training_rights or args.adapter:raise InputError("Focus reviews export labels only. Use --adaptive for local memory.")
                outputs=export(args.pdf,data)
            else:
                outputs=feedback(args.pdf,args.review,args.training_rights,args.adapter)
            _write({args.out_dir/k:v for k,v in outputs.items()},[args.pdf,args.review],False)
            print("Exported "+", ".join(outputs))
            return 0
        if args.command == "locate-heads":
            from .pdf.regions import scan,html
            import json
            if args.focus or args.focus_plus:
                if args.strict or args.adapter or args.second_ocr:
                    raise InputError("Use focus alone. It preserves the full candidate list.")
                from .pdf.focus import focused
                result,ink=focused(args.pdf,args.page,args.region)
            else:
                result,ink=scan(args.pdf,args.page,args.region,corners=args.corners,
                            transcribe=args.read,strict=args.strict,adapter=args.adapter,second_ocr=args.second_ocr,adaptive=args.adaptive)
            extra={}
            if args.focus_plus:
                from .pdf.focus_plus import supplemental
                extra[args.out_dir/"priority-plus.json"]=json.dumps(supplemental(result,ink),indent=2)+"\n"
            _write({**extra,args.out_dir/"locations.json":json.dumps(result,indent=2)+"\n",
                    args.out_dir/"locations.html":html(result,ink)},[args.pdf],False)
            print(f"Review-only image proposals {len(result['heads'])}")
            return 0
        if args.command == "audit-links":
            return _audit_links(args)
        if args.command == "apply-review":
            return _apply_review(args)
        if args.command == "trace-references":
            return _trace(args)
        if args.command == "check-pdf":
            return _check_pdf(args)
        inputs = [args.sheets, args.details]
        reg = load_register(*inputs, complete_register=args.complete_register)
        if args.command == "register":
            _write({args.out: reg.model_dump_json(indent=2) + "\n"}, inputs, args.overwrite)
            print(f"Sheets {len(reg.sheets)} | Details {len(reg.details)} | Duplicate keys {len(reg.duplicates)}")
            return 0
        report = check_references(reg, load_references(args.references))
        changes = None
        if args.previous_report is not None:
            from .reports.revisions import comparison
            inputs.append(args.previous_report)
            changes = comparison(args.previous_report, report)
        _write({args.out_dir / "report.json": report.model_dump_json(indent=2) + "\n",
                args.out_dir / "report.md": markdown(report, shared_targets=True, changes=changes)},
               [*inputs, args.references], args.overwrite)
        return _summary(report, args.fail_on_findings)
    except InputError as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"Output error: {exc.strerror or exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

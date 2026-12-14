"""Command line.

    cad2usd INPUT.step -o OUTPUT.usda [options]          one-shot conversion (v0.1)
    cad2usd update INPUT.step -p MODEL.usda [--dry-run]  layered import / re-import (v0.2)
    cad2usd held [restore|drop] ... -p MODEL.usda        list, restore or drop held edits
    cad2usd backups [restore NAME --step FILE] -p MODEL.usda
    cad2usd locate MODEL.usda IR.json REPORT.json [--json]  geometric-ir results -> USD prims (ADR 0010)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .convert import ConvertSettings, convert
from .step_reader import StepReadError
from .tessellate import TessellationSettings
from .usd_writer import WriteSettings


def _add_mesh_options(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--linear-deflection", type=float, default=0.1, metavar="MM",
                    help="max chordal deviation of the mesh from the surface, mm (default 0.1)")
    ap.add_argument("--angular-deflection", type=float, default=0.5, metavar="RAD",
                    help="max angle between adjacent mesh segments, radians (default 0.5)")
    ap.add_argument("--up-axis", choices=["Z", "Y"], default="Z",
                    help="Z keeps CAD coordinates (default); Y rotates the root -90 deg about X")
    ap.add_argument("--no-instancing", action="store_true", help="do not mark part occurrences instanceable")


def _settings(ap: argparse.ArgumentParser, args) -> ConvertSettings:
    if args.linear_deflection <= 0 or args.angular_deflection <= 0:
        ap.error("deflections must be positive")
    return ConvertSettings(
        tessellation=TessellationSettings(args.linear_deflection, args.angular_deflection),
        write=WriteSettings(up_axis=args.up_axis, instancing=not args.no_instancing),
    )


_SYMBOL = {"matched": "=", "added": "+", "removed": "-", "ambiguous": "?"}


def format_plan(report: dict, verbose: bool = False) -> str:
    """Human-readable re-import plan: what keeps its edits, what is held, what changes."""
    s = report["summary"]
    lines = [f"{report['mode']} of {report['input']}"
             + (f" (previous: {report['previous_input']}, revision {report['revision'] - 1})" if report["previous_input"] else "")
             + (" -- DRY RUN, nothing written" if report["dry_run"] else "")]
    rules = ", ".join(f"{k} {v}" for k, v in sorted(s.get("matched_by_rule", {}).items()))
    lines.append(f"  matched {s.get('matched', 0)}" + (f" ({rules})" if rules else "")
                 + f", added {s.get('added', 0)}, removed {s.get('removed', 0)}, ambiguous {s.get('ambiguous', 0)}")
    lines.append(f"  edits to quarantine: {s['edits_quarantined']}, kept edits on changed parts to review: {s['edits_to_review']}")
    for d in report["decisions"]:
        interesting = report["mode"] == "reimport" and (d["status"] != "matched" or d.get("changes"))
        if not (interesting or verbose):
            continue
        path = d.get("old_path") or d.get("new_path")
        extra = []
        if d.get("rule"):
            extra.append(f"by {d['rule']}")
        if d.get("changes"):
            extra.append(", ".join(d["changes"]))
            if "renamed" in d["changes"]:
                extra.append(f"new name '{d['name']}'")
        if d["status"] == "added":
            path = d["new_path"]
        if d.get("candidates"):
            extra.append("candidates: " + ", ".join(d["candidates"]))
        if d.get("reason"):
            extra.append(d["reason"])
        lines.append(f"  {_SYMBOL[d['status']]} {d['status']:9} {path}" + (f"  [{'; '.join(extra)}]" if extra else ""))
    for q in report["quarantined_edits"]:
        lines.append(f"  ! hold edits of {q['path']} ({q['status']}): {', '.join(q['properties']) or '(prim only)'}")
    for r in report["kept_edits_on_changed_parts"]:
        note = f" -- edit overrides the CAD change: {', '.join(r['edit_overrides_cad_change'])}" if r["edit_overrides_cad_change"] else ""
        lines.append(f"  ~ review {r['path']} ({', '.join(r['changes'])}){note}")
    for w in report["warnings"]:
        lines.append(f"  warning: {w}")
    return "\n".join(lines)


def update_main(argv: list[str]) -> int:
    from .project import update  # imports USD layer tools only when needed

    ap = argparse.ArgumentParser(
        prog="cad2usd update",
        description="Import a STEP file into a layered USD project, or re-import a revision while keeping "
                    "production edits on the right parts. Edits that cannot be placed safely are held "
                    "in the quarantine layer, never attached to another part.")
    ap.add_argument("input", help="STEP file (.step/.stp)")
    ap.add_argument("-p", "--project", required=True, metavar="MODEL.usda",
                    help="project root layer; sibling files (.edits/.geom/.quarantine.usda, .partmap.json) are created next to it")
    ap.add_argument("-n", "--dry-run", action="store_true", help="print the plan and write nothing")
    ap.add_argument("-v", "--verbose", action="store_true", help="list every decision, not only changes")
    _add_mesh_options(ap)
    args = ap.parse_args(argv)
    if not args.project.endswith(".usda"):
        ap.error("--project must be a .usda file")
    try:
        report = update(args.input, args.project, _settings(ap, args), dry_run=args.dry_run)
    except StepReadError as e:
        print(f"cad2usd: error: {e}", file=sys.stderr)
        return 2
    print(format_plan(report, args.verbose))
    if not args.dry_run:
        print(f"wrote {args.project} (revision {report['revision']})"
              + (f"; backup in {report['backup']}" if report.get("backup") else ""))
    return 0


def _project_arg(ap: argparse.ArgumentParser, sub: bool = False) -> None:
    """`-p` is accepted before or after the subcommand."""
    ap.add_argument("-p", "--project", metavar="MODEL.usda", help="project root layer (required)",
                    **({"default": argparse.SUPPRESS} if sub else {}))


def _project(ap: argparse.ArgumentParser, args):
    from .project import ProjectFiles
    if not args.project:
        ap.error("the following arguments are required: -p/--project")
    return ProjectFiles(Path(args.project))


def held_main(argv: list[str]) -> int:
    from .held import HeldEditError, drop_held, list_held, restore_held

    ap = argparse.ArgumentParser(
        prog="cad2usd held",
        description="Held edits are edits whose part could not be identified on re-import; they are kept in "
                    "the quarantine layer, not applied. List them, move one back onto the part you choose "
                    "(merged with edits already there), or drop it. Edits and quarantine are backed up first.")
    sub = ap.add_subparsers(dest="cmd")
    _project_arg(ap)
    r = sub.add_parser("restore", help="move a held edit into the edits layer at --to")
    r.add_argument("source", help="prim path of the held edit (as listed), or of a prim below it")
    r.add_argument("--to", required=True, metavar="PRIM", help="occurrence of the current revision to put it on")
    r.add_argument("--overwrite", action="store_true", help="on conflicts with edits already there, the held values win")
    r.add_argument("-n", "--dry-run", action="store_true", help="show what would happen and write nothing")
    _project_arg(r, sub=True)
    d = sub.add_parser("drop", help="discard a held edit")
    d.add_argument("source", help="prim path of the held edit, or of a prim below it")
    d.add_argument("-n", "--dry-run", action="store_true", help="show what would happen and write nothing")
    _project_arg(d, sub=True)
    args = ap.parse_args(argv)
    files = _project(ap, args)
    try:
        if args.cmd is None:
            held = list_held(files)
            if not held:
                print("no held edits")
            for h in held:
                print(f"{h['path']}  [{h['status']} at revision {h['revision']} ({h['input']}): {h['reason']}]")
                if h["candidates"]:
                    print(f"    candidates: {', '.join(h['candidates'])}")
                print(f"    edits: {', '.join(h['properties']) or '(prim only)'}")
            return 0
        if args.cmd == "restore":
            plan = restore_held(files, args.source, args.to, args.overwrite, args.dry_run)
            verb = "would restore" if args.dry_run else "restored"
            print(f"{verb} {plan['source']} -> {plan['target']}"
                  + (" (merged with existing edits)" if plan["merged"] else "")
                  + (f"; held values win for: {', '.join(plan['overwritten'])}" if plan["overwritten"] else ""))
        else:
            plan = drop_held(files, args.source, args.dry_run)
            print(f"{'would drop' if args.dry_run else 'dropped'} {plan['source']}: {', '.join(plan['properties']) or '(prim only)'}")
        if plan.get("backup"):
            print(f"backup in {plan['backup']}")
    except HeldEditError as e:
        print(f"cad2usd held: error: {e}", file=sys.stderr)
        return 2
    return 0


def backups_main(argv: list[str]) -> int:
    from .held import HeldEditError, list_backups, restore_backup

    ap = argparse.ArgumentParser(
        prog="cad2usd backups",
        description="List backups of the user-owned files, or restore one. Restoring backs up the current "
                    "state first, puts the backup back and regenerates the geometry from --step, which must be "
                    "the STEP file the backup was made from.")
    sub = ap.add_subparsers(dest="cmd")
    _project_arg(ap)
    r = sub.add_parser("restore", help="restore a backup")
    r.add_argument("name", help="backup name, as listed (e.g. 001)")
    r.add_argument("--step", required=True, help="the STEP file the backup was made from")
    r.add_argument("--force", action="store_true", help="restore even if --step does not match the backup's source")
    _project_arg(r, sub=True)
    _add_mesh_options(r)
    args = ap.parse_args(argv)
    files = _project(ap, args)
    try:
        if args.cmd is None:
            bs = list_backups(files)
            if not bs:
                print("no backups")
            for b in bs:
                print(f"{b['name']}  revision {b['revision']} ({b['source']}): {', '.join(b['files'])}")
            return 0
        report = restore_backup(files, args.name, args.step, _settings(r, args), args.force)
    except (HeldEditError, StepReadError) as e:
        print(f"cad2usd backups: error: {e}", file=sys.stderr)
        return 2
    print(format_plan(report))
    print(f"restored backup {args.name} as revision {report['revision']}; previous state saved in {report['saved_before_restore']}")
    return 0


def locate_main(argv: list[str]) -> int:
    from .ir_links import IRLinkError, dumps, format_located, locate_report

    ap = argparse.ArgumentParser(
        prog="cad2usd locate",
        description="Show which USD prims and triangles each result of a geometric-ir verification report is "
                    "about. IR.json is a copy of the IR document written with the USD (model.ir.json or "
                    "<output>.ir.json) with propositions added; REPORT.json is `geometric-ir check IR.json`.")
    ap.add_argument("usd", help="the USD written by cad2usd (MODEL.usda, or the one-shot output)")
    ap.add_argument("ir", help="the IR document that was checked (with assertions)")
    ap.add_argument("report", help="the verification report of that document")
    ap.add_argument("--json", action="store_true", help="print JSON")
    args = ap.parse_args(argv)
    try:
        results = locate_report(args.usd, args.ir, args.report)
    except (IRLinkError, OSError, ValueError) as e:
        print(f"cad2usd locate: error: {e}", file=sys.stderr)
        return 2
    print(dumps(results) if args.json else format_located(results), end="" if args.json else "\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] in ("update", "held", "backups", "locate"):
        return {"update": update_main, "held": held_main, "backups": backups_main,
                "locate": locate_main}[argv[0]](argv[1:])
    ap = argparse.ArgumentParser(
        prog="cad2usd", description="Convert a STEP file to OpenUSD. "
                                    "For layered import / re-import with edit retention: cad2usd update --help")
    ap.add_argument("input", help="STEP file (.step/.stp)")
    ap.add_argument("-o", "--output", required=True, help="output USD file (.usda, .usdc or .usd)")
    _add_mesh_options(ap)
    ap.add_argument("--report", metavar="PATH", help="report JSON path (default: <output>.report.json)")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = ap.parse_args(argv)

    try:
        report = convert(args.input, args.output, _settings(ap, args), args.report)
    except StepReadError as e:
        print(f"cad2usd: error: {e}", file=sys.stderr)
        return 2

    c = report["counts"]
    print(f"wrote {args.output}: {c['part_occurrences']} part occurrences, {c['definitions']} definitions, "
          f"{c['triangles_in_prototypes']} triangles")
    for w in report["warnings"]:
        print(f"warning: {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

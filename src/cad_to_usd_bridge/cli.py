"""Command line.

    cad2usd INPUT.step -o OUTPUT.usda [options]          one-shot conversion (v0.1)
    cad2usd update INPUT.step -p MODEL.usda [--dry-run]  layered import / re-import (v0.2)
"""
from __future__ import annotations

import argparse
import sys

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


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] == "update":
        return update_main(argv[1:])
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

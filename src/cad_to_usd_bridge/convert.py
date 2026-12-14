"""STEP → USD conversion: read, tessellate each definition once, write USD and a JSON report."""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pxr import Sdf

from . import __version__
from .step_reader import Node, provenance, read_step, write_ir
from .tessellate import MeshData, TessellationSettings, tessellate
from .usd_writer import WriteSettings, write_usd


@dataclass(frozen=True)
class ConvertSettings:
    tessellation: TessellationSettings = field(default_factory=TessellationSettings)
    write: WriteSettings = field(default_factory=WriteSettings)


def _count(node: Node) -> tuple[int, int]:
    """(part occurrences, assembly nodes) below and including node."""
    if node.definition is not None:
        return 1, 0
    parts, asms = 0, 1
    for c in node.children:
        p, a = _count(c)
        parts, asms = parts + p, asms + a
    return parts, asms


def convert(step_path: str | Path, usd_path: str | Path, settings: ConvertSettings = ConvertSettings(),
            report_path: str | Path | None = None) -> dict:
    """Convert one STEP file. Returns the report dict (also written as JSON next to the USD file)."""
    t0 = time.perf_counter()
    step_path, usd_path = Path(step_path), Path(usd_path)
    usd_path.parent.mkdir(parents=True, exist_ok=True)
    if usd_path.exists() and not Sdf.Layer.Find(str(usd_path)):
        usd_path.unlink()  # a stale file from an earlier run; new_layer() handles layers open in-process

    scene = read_step(step_path, settings.tessellation)
    t_read = time.perf_counter()
    meshes: dict[str, MeshData] = {k: tessellate(d.shape, settings.tessellation) for k, d in scene.definitions.items()}
    t_mesh = time.perf_counter()
    ir_path = usd_path.with_suffix(".ir.json")  # the geometric-ir document of this read (ADR 0010)
    ir_sha = write_ir(scene, ir_path)
    parts = write_usd(scene, meshes, str(usd_path), settings.write, source_file=step_path.name,
                      ir_file=(ir_path.name, ir_sha))
    t_write = time.perf_counter()

    warnings: list[str] = []
    definitions = []
    for key, d in scene.definitions.items():
        m = meshes[key]
        mesh_area = m.mesh_area()
        rel = abs(mesh_area - m.brep_area) / m.brep_area if m.brep_area > 0 else None
        if m.faces_missing:
            warnings.append(f"{d.name}: {m.faces_missing} of {m.faces_total} faces have no triangulation")
        definitions.append({
            "name": d.name,
            "prototype": next((p.prototype for p in parts if p.definition_name == d.name), None),
            "occurrences": sum(1 for p in parts if p.definition_name == d.name),
            "triangles": m.triangle_count,
            "faces": m.faces_total,
            "faces_missing": m.faces_missing,
            "max_deflection_mm": m.max_deflection,
            "area_brep_mm2": m.brep_area,
            "area_mesh_mm2": mesh_area,
            "area_rel_error": rel,
        })

    n_parts, n_asm = _count(scene.root)
    report = {
        "tool": "cad-to-usd-bridge",
        "version": __version__,
        "input": step_path.name,
        "output": usd_path.name,
        "provenance": provenance(scene),
        "ir": {"file": ir_path.name, "sha256": ir_sha},
        "settings": {
            "linear_deflection_mm": settings.tessellation.linear_deflection,
            "angular_deflection_rad": settings.tessellation.angular_deflection,
            "up_axis": settings.write.up_axis,
            "instancing": settings.write.instancing,
        },
        "units": {"length": "mm", "metersPerUnit": 0.001},
        "counts": {
            "part_occurrences": n_parts,
            "assemblies": n_asm,
            "definitions": len(scene.definitions),
            "triangles_in_prototypes": sum(m.triangle_count for m in meshes.values()),
        },
        "parts": [asdict(p) for p in parts],
        "definitions": definitions,
        "warnings": warnings,
        "timing_s": {
            "read": round(t_read - t0, 3),
            "tessellate": round(t_mesh - t_read, 3),
            "write": round(t_write - t_mesh, 3),
        },
    }
    rp = Path(report_path) if report_path else usd_path.with_suffix(".report.json")
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return report

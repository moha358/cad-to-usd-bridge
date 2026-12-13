"""Held edits and backups of a layered project (docs/design/layers.md).

    list_held        what the quarantine layer holds, with the reason it was held
    restore_held     move a held spec into the edits layer at a path you choose (merging if one exists)
    drop_held        discard a held spec
    list_backups     backups of user-owned files, one per re-import or held-edit change
    restore_backup   put a backup back and regenerate the geometry from the matching STEP file

The tool never decides where a held edit belongs: the user names the target. Every change backs up
the edits and quarantine layers first.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from pxr import Sdf

from .project import QUARANTINE_KEY, ProjectFiles, backup, file_sha256, load_partmap, open_layer, update

FIELDS_NOT_MERGED = {"specifier", "typeName", "customData", "apiSchemas", "primOrder", "propertyOrder"}


class HeldEditError(Exception):
    pass


def _quarantine(files: ProjectFiles) -> Sdf.Layer:
    if not files.quarantine.is_file():
        raise HeldEditError(f"no held edits: {files.quarantine.name} does not exist")
    return open_layer(files.quarantine)


def _held_root(q: Sdf.Layer, path: Sdf.Path) -> Sdf.PrimSpec | None:
    for p in path.GetPrefixes()[::-1]:
        spec = q.GetPrimAtPath(p)
        if spec and QUARANTINE_KEY in spec.customData:
            return spec
    return None


def _props(spec: Sdf.PrimSpec, prefix: str = "") -> list[str]:
    out = [prefix + p.name for p in spec.properties]
    for c in spec.nameChildren:
        out += _props(c, f"{prefix}{c.name}/")
    return out


def list_held(files: ProjectFiles) -> list[dict]:
    if not files.quarantine.is_file():
        return []
    q = open_layer(files.quarantine)
    out = []

    def walk(spec: Sdf.PrimSpec) -> None:
        info = spec.customData.get(QUARANTINE_KEY)
        if info is not None:
            out.append({"path": str(spec.path), "revision": info.get("revision"), "input": info.get("input"),
                        "status": info.get("status"), "reason": info.get("reason"),
                        "candidates": list(info.get("candidates") or []), "properties": _props(spec)})
            return
        for c in spec.nameChildren:
            walk(c)

    for c in q.pseudoRoot.nameChildren:
        walk(c)
    return out


# ------------------------------------------------------------------ merge
def _remap(path: Sdf.Path, src: Sdf.Path, dst: Sdf.Path) -> Sdf.Path:
    return path.ReplacePrefix(src, dst) if path.HasPrefix(src) else path


def _remap_list_op(op, src: Sdf.Path, dst: Sdf.Path):
    for field in ("explicitItems", "prependedItems", "appendedItems", "deletedItems", "orderedItems", "addedItems"):
        items = list(getattr(op, field))
        if items:
            setattr(op, field, [_remap(p, src, dst) for p in items])


def _remap_paths(spec: Sdf.PrimSpec, src: Sdf.Path, dst: Sdf.Path) -> None:
    """Targets and connections that pointed inside the held subtree point inside the restored one."""
    for prop in spec.properties:
        if isinstance(prop, Sdf.RelationshipSpec):
            _remap_list_op(prop.targetPathList, src, dst)
        else:
            _remap_list_op(prop.connectionPathList, src, dst)
    for c in spec.nameChildren:
        _remap_paths(c, src, dst)


def _conflicts(src: Sdf.PrimSpec, dst: Sdf.PrimSpec, rel: str = "") -> list[str]:
    out = []
    for p in src.properties:
        if p.name in dst.properties:
            out.append(rel + p.name)
    for key in src.ListInfoKeys():
        if key not in FIELDS_NOT_MERGED and key in dst.ListInfoKeys() and src.GetInfo(key) != dst.GetInfo(key):
            out.append(f"{rel}({key})")
    for c in src.nameChildren:
        d = dst.nameChildren.get(c.name)
        if d is not None:
            out += _conflicts(c, d, f"{rel}{c.name}/")
    return out


def _merge(q: Sdf.Layer, src: Sdf.PrimSpec, edits: Sdf.Layer, dst_path: Sdf.Path, overwrite: bool) -> None:
    dst = edits.GetPrimAtPath(dst_path)
    if dst is None:
        Sdf.CreatePrimInLayer(edits, dst_path)
        Sdf.CopySpec(q, src.path, edits, dst_path)
        return
    for p in src.properties:
        if p.name in dst.properties:
            if not overwrite:
                continue
            dst.RemoveProperty(dst.properties[p.name])
        Sdf.CopySpec(q, p.path, edits, dst_path.AppendProperty(p.name))
    for key in src.ListInfoKeys():
        if key == "apiSchemas":
            have = list(dst.GetInfo(key).prependedItems) if key in dst.ListInfoKeys() else []
            add = [s for s in src.GetInfo(key).prependedItems if s not in have]
            if add:
                op = dst.GetInfo(key) if key in dst.ListInfoKeys() else Sdf.TokenListOp()
                op.prependedItems = have + add
                dst.SetInfo(key, op)
        elif key not in FIELDS_NOT_MERGED and (overwrite or key not in dst.ListInfoKeys()):
            dst.SetInfo(key, src.GetInfo(key))
    for c in src.nameChildren:
        _merge(q, c, edits, dst_path.AppendChild(c.name), overwrite)


def _remove(layer: Sdf.Layer, path: Sdf.Path) -> None:
    """Remove the spec at `path`, and the empty `over` ancestors it leaves behind."""
    while path != Sdf.Path.absoluteRootPath:
        batch = Sdf.BatchNamespaceEdit()
        batch.Add(Sdf.NamespaceEdit.Remove(path))
        if not layer.Apply(batch):
            raise RuntimeError(f"could not remove {path} from {layer.identifier}")
        path = path.GetParentPath()
        spec = layer.GetPrimAtPath(path)
        if (spec is None or spec.specifier != Sdf.SpecifierOver or spec.properties or spec.nameChildren
                or QUARANTINE_KEY in spec.customData or spec.ListInfoKeys() != ["specifier"]):
            return


def _live_paths(files: ProjectFiles) -> set[str]:
    pm = load_partmap(files)
    if pm is None:
        raise HeldEditError(f"not a project: {files.partmap.name} does not exist")
    return {r.path for r in pm["occurrences"]}


def restore_held(files: ProjectFiles, src: str, dest: str, overwrite: bool = False, dry_run: bool = False) -> dict:
    """Move the held spec at `src` (a held prim or a prim below one) to `dest` in the edits layer.

    `dest` must be an occurrence of the current revision. Spec children that are `over`s must also land
    on current occurrences (otherwise they would make orphan prims); children the user defined (`def`)
    are copied as they are. If the edits layer already has a spec at `dest`, the held spec is merged
    into it: properties and metadata it does not have are added; conflicting ones stop the restore,
    unless `overwrite` (then the held values win).
    """
    q = _quarantine(files)
    src_path, dst_path = Sdf.Path(src), Sdf.Path(dest)
    spec = q.GetPrimAtPath(src_path)
    if spec is None or _held_root(q, src_path) is None:
        raise HeldEditError(f"{src} is not a held edit (see: cad2usd held -p {files.root.name})")
    live = _live_paths(files)
    if dest not in live:
        raise HeldEditError(f"{dest} is not an occurrence of the current revision")

    orphans = []

    def check(s: Sdf.PrimSpec) -> None:
        for c in s.nameChildren:
            target = str(c.path.ReplacePrefix(src_path, dst_path))
            if c.specifier == Sdf.SpecifierOver and target not in live:
                orphans.append(target)
            elif c.specifier == Sdf.SpecifierOver:
                check(c)
    check(spec)
    if orphans:
        raise HeldEditError("these child edits would not land on a current occurrence: " + ", ".join(orphans)
                            + f". Restore them one by one with their own --to, or drop them")

    edits = open_layer(files.edits)
    existing = edits.GetPrimAtPath(dst_path)
    conflicts = _conflicts(spec, existing) if existing else []
    if conflicts and not overwrite:
        raise HeldEditError(f"{dest} already has edits for: {', '.join(conflicts)} (use --overwrite to let the held values win)")
    plan = {"source": src, "target": dest, "merged": existing is not None, "overwritten": conflicts,
            "properties": _props(spec), "dry_run": dry_run}
    if dry_run:
        return plan

    plan["backup"] = backup(files, "held")
    try:
        _merge(q, spec, edits, dst_path, overwrite)
        restored = edits.GetPrimAtPath(dst_path)
        data = dict(restored.customData)
        if data.pop(QUARANTINE_KEY, None) is not None:
            if data:
                restored.customData = data
            else:
                restored.ClearInfo("customData")
        if src_path != dst_path:
            _remap_paths(restored, src_path, dst_path)
        _remove(q, src_path)
    except Exception:
        edits.Reload(force=True)  # nothing was saved: drop the half-made change and its backup
        q.Reload(force=True)
        shutil.rmtree(files.root.parent / plan["backup"])
        raise
    edits.Save()
    q.Save()
    return plan


def drop_held(files: ProjectFiles, src: str, dry_run: bool = False) -> dict:
    q = _quarantine(files)
    src_path = Sdf.Path(src)
    spec = q.GetPrimAtPath(src_path)
    if spec is None or _held_root(q, src_path) is None:
        raise HeldEditError(f"{src} is not a held edit (see: cad2usd held -p {files.root.name})")
    plan = {"source": src, "properties": _props(spec), "dry_run": dry_run}
    if dry_run:
        return plan
    plan["backup"] = backup(files, "held")
    try:
        _remove(q, src_path)
    except Exception:
        q.Reload(force=True)
        shutil.rmtree(files.root.parent / plan["backup"])
        raise
    q.Save()
    return plan


# ------------------------------------------------------------------ backups
def list_backups(files: ProjectFiles) -> list[dict]:
    if not files.backups.is_dir():
        return []
    out = []
    for d in sorted(p for p in files.backups.iterdir() if p.is_dir()):
        pm = d / files.partmap.name
        meta = json.loads(pm.read_text()) if pm.is_file() else {}
        out.append({"name": d.name, "revision": meta.get("revision"), "source": meta.get("source"),
                     "files": sorted(f.name for f in d.iterdir())})
    return out


def restore_backup(files: ProjectFiles, name: str, step: str | Path, settings=None, force: bool = False) -> dict:
    """Put backup `name` back and regenerate the geometry from `step`, the STEP file it was made from.

    The current edits, quarantine and part map are backed up first. The revision number keeps counting
    up: the restore is recorded as a new revision.
    """
    bdir = files.backups / name
    bpm_file = bdir / files.partmap.name
    if not bpm_file.is_file():
        raise HeldEditError(f"no backup named {name} (see: cad2usd backups -p {files.root.name})")
    bpm = json.loads(bpm_file.read_text())
    step = Path(step)
    if not force:
        if bpm.get("source_sha256"):
            if bpm["source_sha256"] != file_sha256(step):
                raise HeldEditError(f"{step.name} is not the file backup {name} was made from ({bpm['source']}); "
                                    "use --force to restore anyway")
        elif bpm.get("source") != step.name:
            raise HeldEditError(f"backup {name} was made from {bpm.get('source')}, not {step.name}; "
                                "use --force to restore anyway")
    current = load_partmap(files)
    if current is None:
        raise HeldEditError(f"not a project: {files.partmap.name} does not exist")

    saved = backup(files, "before-restore")
    for f in (files.edits, files.quarantine):
        if (bdir / f.name).is_file():
            shutil.copy2(bdir / f.name, f)
        elif f.is_file() and f == files.quarantine:
            f.unlink()
    bpm["revision"] = current["revision"]  # keep counting up
    files.partmap.write_text(json.dumps(bpm, indent=2, ensure_ascii=False) + "\n")
    report = update(step, files.root, settings) if settings is not None else update(step, files.root)
    report["restored_from_backup"] = name
    report["saved_before_restore"] = saved
    files.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return report

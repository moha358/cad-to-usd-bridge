# Comparison with existing tools

Dates: 2026-12-11 (converters), 2026-12-12 (Datasmith matching, DCC importers), 2026-12-13 (visualisation tools, fascat).
Method: official documentation, READMEs, GitHub API and PyPI metadata. **Only `usd-convert-cad` was run** ([observation](usd-convert-cad-observation.md)); everything else is from documentation.
Legend: ✅ documented / ❌ documented as not supported / ➖ not mentioned (not proof of absence)

## 1. Open STEP → USD converters

| | [Omniverse CAD Converter](https://github.com/NVIDIA-Omniverse/usd-convert-cad) (`usd-convert-cad` 0.4.0) | [step-to-usd](https://github.com/Hakhyun-Kim/step-to-usd) | [CAD2Mesh](https://github.com/Benn25/CAD2Mesh) | [fascat](https://github.com/pavelsimo/fascat) |
|---|---|---|---|---|
| Kind | NVIDIA CLI / Python package on Tech Soft 3D HOOPS Exchange | personal project (OCCT + pxr) | desktop GUI for Blender | Python library + CLI (OCCT-based), pip-installable |
| Input | STEP/IGES, SolidWorks, CATIA, Creo, NX, JT, IFC, Revit, DWG… ✅ | STEP ✅ | STEP ✅ | STEP, IGES, BREP, JT ✅ |
| Output | USD | USD | mesh formats | USD, glTF, OBJ, STL, FBX |
| Assembly hierarchy | ✅ | ❌ single solid | ✅ | ✅ |
| Instancing | ✅ none / reference / instanceable | ✅ | ✅ | ➖ |
| Units / up axis | ✅ (`--up-axis` changes metadata only) | ✅ | ✅ | ➖ |
| Tessellation control | ✅ LOD presets | ✅ linear deflection | ✅ | ✅ sag, angle, edge length, LODs, decimation |
| Validation | ➖ | ✅ 28 checks on reload | ✅ watertightness | ✅ `fascat validate`, turntable renders |
| Generated / production layer split | ➖ (`--composition-style` is about external sub-assemblies, not edits) | asset / scene layers (physics state, not production edits) | ➖ | ➖ |
| **Part ID ↔ prim path map** | ➖ | ➖ | ➖ | ➖ |
| **Edits kept on re-import** | ➖ | ❌ out of scope | ➖ | ➖ |
| License | **NVIDIA proprietary** (+ HOOPS Exchange notices) | none set | none set | MIT |

As a converter, this project offers less than `usd-convert-cad` (formats) or fascat (mesh pipeline, packaging). It does not compete on conversion.

## 2. Unreal Engine Datasmith re-import
Sources: [Datasmith Reimport Workflow](https://dev.epicgames.com/documentation/unreal-engine/datasmith-reimport-workflow-in-unreal-engine) (UE 5.9 docs), [Datasmith Export SDK Guidelines](https://dev.epicgames.com/documentation/unreal-engine/datasmith-export-sdk-guidelines) (UE 5.9), [Datasmith Import Process](https://dev.epicgames.com/documentation/unreal-engine/datasmith-import-process-in-unreal-engine?application_version=5.1) (UE 5.1).

- Re-import **keeps production edits** that Datasmith tracks as overrides (material assignments, actor transforms) and Unreal-specific properties. New objects are added, deleted ones removed — but **actors with overrides are not deleted** until the user does so. Re-parenting is applied.
- Meshes, textures and material instances are regenerated only when changed in the source; edits that are not tracked overrides can be overwritten on regenerated assets (documented warning).
- **Matching**: every entity must carry a **persistent unique identifier** supplied by the exporter — the element `name`, unique and unchanged across exports ("a GUID … is a good candidate"; "do not use the user-given name"). Display names are a separate `label`. Changes are detected with per-element hashes. "Relying on names is not a good strategy, since several objects can have the same name."
- Not found in the documentation: how stable IDs are derived when the **Datasmith CAD translator imports STEP directly** (STEP files usually have no stable IDs, see [step-persistent-ids.md](step-persistent-ids.md)); behaviour for same-name parts and renames; any error rates. Unreal Engine was not run.

Implication: "edits survive re-import" is not new. Datasmith delegates identity to stable IDs from the source application; this project does the same when IDs exist. A difference can only exist for **inputs without stable IDs**, where this project decides with recorded evidence, holds uncertain cases, and publishes measured error rates ([ADR 0003](../adr/0003-positioning.md)).

## 3. Visualisation tools with CAD update (documentation, 2026-12-13)

| Tool | What is documented | How parts are identified |
|---|---|---|
| KeyShot LiveLinking | updating the model from the CAD application "without losing any material assignments, animations, lighting…" ([KeyShot manual](https://manuals.keyshot.com/kss2026/en-us/manual/livelinking.html)) | via the plugin for each CAD application (not documented in detail) |
| Autodesk VRED | smart / source references can be re-imported; a VRED 2020.3 release note says scene data is kept "as long as the new imported geometry and structure does not differ" ([forum post](https://forums.autodesk.com/t5/vred-forum/what-s-new-vred-2020-3-design-amp-professional/td-p/9198306); read as a search excerpt only) | structure of the reference |
| realvirtual.io CAD Updater (Unity, Pro) | compares a new import with the current one, shows deleted / added / changed mesh / moved, keeps changes made in Unity; manual "Keep" and "Replace by update" ([docs](https://doc.realvirtual.io/basics/cad-import/cad-updater)) | **path of names** (e.g. `Assembly2\|Subassembly3\|Part1`): "ensure that part names remain unchanged and the part structure is not reordered" |
| Unity Pixyz / Asset Transformer | re-import and update of PLM-XML parts; prefab content updated while keeping references ([docs](https://docs.unity3d.com/Packages/com.unity.industry.toolkit@3.1/manual/assets-management.html)) | ➖ |
| 3ds Max File Link | reload keeps transforms, and material assignments for DWG ([docs](https://help.autodesk.com/cloudhelp/2027/ENU/3dsMax-Interoperability/files/linking_autocad_fbx_or_revit_files/GUID-81F21D8B-006B-44A9-AF34-C6742D8C09D4.html)) | DWG/DXF, FBX, RVT only — **not STEP** |

All are commercial and tied to one application. Where the identification is documented, it relies either on IDs from the CAD application or on **names and structure staying the same** — the condition under which a path-based baseline mis-inherits in this project's evaluation ([results](../evaluation/results.md): `delete_middle`, `reorder`).

## 4. DCC STEP importers (documentation, 2026-12-12)

| DCC | STEP import | Edits kept on re-import of a revision | Source |
|---|---|---|---|
| Cinema 4D | ✅ (IGES/STEP/JT/SolidWorks/CATIA V5), tessellation settings, instances kept | ➖ | [Maxon: CAD Import](https://help.maxon.net/c4d/en-us/Content/html/58141.html) |
| Maya | ✅ `STP_ATF` (ATF plugin); an Autodesk support article says ATF was removed on macOS from Maya 2019 | ➖ | [Supported formats (2026)](https://help.autodesk.com/cloudhelp/2026/ENU/Maya-ManagingScenes/files/GUID-69BC066D-D4D8-4B12-900C-CF42E798A5D6.htm), [support article](https://www.autodesk.com/support/technical/article/caas/sfdcarticles/sfdcarticles/Cannot-export-STEP-files-from-Maya-2019-on-Mac.html) |
| Blender | no built-in STEP import; third-party add-ons (STEP Importer via Cascadio → glTF; STEPper Reborn, OCCT) | ➖ ("Regenerate Part" re-tessellates the same file; not a revision re-import) | [STEP Importer](https://extensions.blender.org/add-ons/step-importer), [STEPper Reborn](https://extensions.blender.org/add-ons/stepper-reborn) |

## 5. Summary
1. Conversion itself is well covered; this project does not compete on it.
2. Keeping edits on CAD updates exists in commercial tools (Datasmith, KeyShot, VRED, realvirtual). Among the open-source converters examined, none documents a part-ID map or edit retention on re-import.
3. The documented identification in existing tools relies on stable IDs from the source application or on unchanged names and structure. This project's specific contribution is the behaviour **without** stable IDs (holding uncertain cases rather than guessing) and the **published measurement** of mis-inheritance against ground truth — within the limits stated in [known-limitations.md](../known-limitations.md).
4. ➖ means "not documented", not "absent". Only `usd-convert-cad` was run.

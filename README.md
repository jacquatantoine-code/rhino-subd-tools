# rhino-subd-tools

A few Python tools for Rhino, mostly for SubD modeling. I made them for things I felt were missing in Rhino. Free to use and modify (MIT License).

Tested on Rhino 9 for Windows. Most of them also run on Rhino 8.

## Tools

### SubD

| Script | Suggested alias | What it does |
|---|---|---|
| `FlattenSubD.py` | `fl` | Flattens selected SubD faces, edges or vertices onto a plane. The first component you select is the reference (face plane, plane through an edge, or best fit through a vertex). Works across several SubDs. |
| `GridFill.py` | `gf` | Blender-style Grid Fill. Select the boundary edges of a hole and it gets filled with a quad grid. Span, Offset and Smooth can be tweaked afterwards. Keeps native Reflect symmetry. Rhino 9 only. |
| `SubDCircle.py` | `cir` | Turns a SubD edge loop (or the outline of selected faces) into a perfect circle, like LoopTools Circle in Blender. Options for radius, even spacing and flattening. |
| `MergeByDistance.py` | `mbd` | Blender-style Merge by Distance for meshes and SubD, with a live preview of the vertices that will merge. Keeps SubD creases. |
| `SymFix.py` | `symfix` | Cleans a SubD and applies a clean native Reflect / Radiate symmetry: welds duplicates, removes split edges, snaps vertices onto the symmetry planes and flags the ones Rhino might merge on its own. |
| `SymMove.py` | `msym` | Moves SubDs that have native Reflect / Radiate symmetry without breaking them (a regular Move leaves the symmetry plane behind). |
| `SymLive.py` | `sym` | Alternative live radial + reflect symmetry: you edit one slice and the full SubD updates by itself. Bake or Stop when done. |
| `shrink_fatten_subd_interactive.py` | | Interactive Shrink/Fatten (like Alt+S in Blender) on a SubD, its subobjects or grips. |

### Curves and tubes

| Script | Suggested alias | What it does |
|---|---|---|
| `CurveSymmetry.py` | `CrvSym` | Makes a curve symmetric about an axis without splitting it. With Record History on, the link stays: move points on one side and the other side follows. |
| `CurveSymmetryWatch.py` | | Run at startup to restore CrvSym links in a new session. Keep it next to `CurveSymmetry.py`. |
| `MiterTube.py` | `mt` | Turns curves (with or without Curve Piping) into real round tubes with miter cuts at every corner and straight ends. Handy for tube furniture frames. |
| `AlignPoints.py` | `ap` | Aligns control points or point objects on the line between the two farthest ones. |

### Small toggles (good on hotkeys)

| Script | What it does |
|---|---|
| `Subd_wire.py` | Shows / hides SubD wires in the active display mode only. |
| `toggle_soft_transform.py` | Turns SoftTransform on and off. |
| `ToggleIsolate_fast.py` | Isolates the selection, press again to show everything back. |
| `Clipping_toggle.py` | Turns all clipping planes on or off in the active view. |
| `ExportDated.py` | Exports the selection with a dated file name: `YYYY-MM-DD_File_Name.stp`. |

## Install

1. Download the scripts (green **Code** button, then **Download ZIP**) and put them in a folder, for example `C:\RhinoScripts`.
2. In Rhino, open **Options > Aliases** and add an alias, for example:

   ```
   fl    ! _-ScriptEditor _Run "C:\RhinoScripts\FlattenSubD.py"
   ```

   Or put the same macro on a hotkey (**Options > Keyboard**) or a toolbar button.
3. For `CurveSymmetryWatch.py`, add it to **Options > General**, in the box "Run these commands every time Rhino starts":

   ```
   _-ScriptEditor _Run "C:\RhinoScripts\CurveSymmetryWatch.py"
   ```

## Notes

- Everything is undoable with Ctrl+Z.
- Select SubD components with Ctrl+Shift+click before running the command, or run it and pick when asked.
- These are personal tools shared as they are. If something breaks, open an issue or reply on the McNeel forum thread.

## License

MIT, see [LICENSE](LICENSE).

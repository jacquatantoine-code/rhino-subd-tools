# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
"""
ExportDated.py  -  suggested alias "exd"
Exports the selection with a pre-filled name: YYYY-MM-DD_File_Name.stp
- Name = name of the open Rhino file, without the old date at the start
  (2026-10-14_X03_MKII.3dm  ->  2026-12-03_X03_MKII.stp)
  (test of today.3dm  ->  2026-12-03_Test_Of_Today.stp)
- Folder = the Rhino file's folder (or the last folder used)
- The save dialog opens: you can still change the name or the format
  (the last format chosen is remembered)
"""
import os, re, datetime
import Rhino
import scriptcontext as sc

FORMATS = [
    ("STEP (*.stp)", ".stp"),
    ("STEP (*.step)", ".step"),
    ("IGES (*.igs)", ".igs"),
    ("OBJ (*.obj)", ".obj"),
    ("STL (*.stl)", ".stl"),
    ("3MF (*.3mf)", ".3mf"),
    ("FBX (*.fbx)", ".fbx"),
    ("Rhino 3D (*.3dm)", ".3dm"),
    ("DWG (*.dwg)", ".dwg"),
    ("DXF (*.dxf)", ".dxf"),
    ("Illustrator (*.ai)", ".ai"),
    ("PDF (*.pdf)", ".pdf"),
]

def main():
    doc = sc.doc
    # selection
    if not list(doc.Objects.GetSelectedObjects(False, False)):
        go = Rhino.Input.Custom.GetObject()
        go.SetCommandPrompt("Objects to export")
        go.GetMultiple(1, 0)
        if go.CommandResult() != Rhino.Commands.Result.Success:
            return
        for i in range(go.ObjectCount):
            go.Object(i).Object().Select(True)

    today = datetime.date.today().strftime("%Y-%m-%d")
    base = os.path.splitext(doc.Name)[0] if doc.Name else "Export"
    base = re.sub(r"^\d{4}-\d{2}-\d{2}[_ -]*", "", base) or "Export"
    # Format: Capital_At_Start_Of_Each_Word (the rest of each word is kept as is)
    mots = [m for m in re.split(r"[\s_\-]+", base) if m]
    base = "_".join(m[0].upper() + m[1:] for m in mots) or "Export"

    last_ext = sc.sticky.get("ExportDated_ext", ".stp")
    last_dir = sc.sticky.get("ExportDated_dir", None)
    folder = os.path.dirname(doc.Path) if doc.Path else (last_dir or os.path.expanduser("~"))
    if last_dir and os.path.isdir(last_dir) and not doc.Path:
        folder = last_dir

    dlg = Rhino.UI.SaveFileDialog()
    dlg.Title = "Export (name dated automatically)"
    # the last format used comes first in the list
    fmts = sorted(FORMATS, key=lambda f: 0 if f[1] == last_ext else 1)
    dlg.Filter = "|".join("%s|*%s" % (n, e) for n, e in fmts)
    exts = [e for _, e in fmts]
    dlg.InitialDirectory = folder
    dlg.DefaultExt = last_ext.lstrip(".")
    dlg.FileName = "%s_%s%s" % (today, base, last_ext)
    if not dlg.ShowSaveDialog():
        return
    path = dlg.FileName
    ext = os.path.splitext(path)[1].lower()
    if not ext:
        ext = last_ext
        path += ext
    sc.sticky["ExportDated_ext"] = ext
    sc.sticky["ExportDated_dir"] = os.path.dirname(path)

    # Export: the format options show up as usual
    Rhino.RhinoApp.RunScript('_-Export "%s" _Enter _Enter' % path, False)
    if os.path.exists(path):
        print("Exported: %s" % path)
    else:
        print("Export cancelled or failed: %s" % path)

if __name__ == "__main__":
    main()

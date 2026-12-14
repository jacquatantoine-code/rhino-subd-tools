# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# ToggleIsolate_fast.py
# Isolates the selection, whatever the current state:
#   - selection with other objects still visible -> hides everything else
#     (even if already isolated)
#   - nothing more to hide (no selection, or the selection = what is
#     already isolated) -> shows again everything this script hid, in 1 press
# Fast version: plain RhinoCommon, no rhinoscriptsyntax
import Rhino
import scriptcontext as sc

KEY = 'ISOLATE_HIDDEN_IDS'


def main():
    doc = sc.doc
    hidden = list(sc.sticky.get(KEY) or [])
    sel = set(o.Id for o in doc.Objects.GetSelectedObjects(False, False))
    doc.Views.RedrawEnabled = False
    try:
        objs = doc.Objects

        s = Rhino.DocObjects.ObjectEnumeratorSettings()
        s.HiddenObjects = False      # already hidden: left alone
        s.NormalObjects = True
        s.LockedObjects = True
        s.IncludeLights = True
        s.ReferenceObjects = True

        to_hide = []
        if sel:
            to_hide = [o for o in objs.GetObjectList(s) if o.Id not in sel]

        # --- Nothing more to isolate: leave isolation (single press)
        if not to_hide:
            for id in hidden:
                objs.Show(id, True)
            sc.sticky[KEY] = None
            return

        # --- Isolate the selection, even if already isolated
        for o in to_hide:
            if objs.Hide(o, True):
                hidden.append(o.Id)
        sc.sticky[KEY] = hidden
    finally:
        doc.Views.RedrawEnabled = True
        doc.Views.Redraw()


main()

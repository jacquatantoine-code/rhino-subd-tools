# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# Subd_wire.py
# Shows / hides SubD wires only in the display mode
# of the active view. Other display modes are left untouched.
import scriptcontext as sc
from Rhino.Display import DisplayModeDescription as DMD

PROP = "ShowSubDEdges"


def main():
    view = sc.doc.Views.ActiveView
    if view is None:
        return
    mode = view.ActiveViewport.DisplayMode
    attrs = mode.DisplayAttributes
    if not hasattr(attrs, PROP):
        print("Property %s not found in this Rhino version." % PROP)
        return

    v = not getattr(attrs, PROP)
    setattr(attrs, PROP, v)
    DMD.UpdateDisplayMode(mode)
    sc.doc.Views.Redraw()
    print("Wires SubD %s (%s)" % ("ON" if v else "OFF", mode.EnglishName))


main()

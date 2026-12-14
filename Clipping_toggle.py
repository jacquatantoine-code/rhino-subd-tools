# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# Clipping_toggle.py
# Toggles clipping planes in the active view (Rhino 7/8/9)
import Rhino
import scriptcontext as sc

doc = sc.doc
vid = doc.Views.ActiveView.ActiveViewportID
clips = list(doc.Objects.FindByObjectType(Rhino.DocObjects.ObjectType.ClipPlane))

if clips:
    # If at least one clipping plane is active in this view -> all OFF, otherwise all ON
    active = any(vid in c.ClippingPlaneGeometry.ViewportIds() for c in clips)
    doc.Views.RedrawEnabled = False
    try:
        for c in clips:
            g = c.ClippingPlaneGeometry
            if active:
                g.RemoveClipViewportId(vid)
            else:
                g.AddClipViewportId(vid)
            c.CommitChanges()
    finally:
        doc.Views.RedrawEnabled = True
        doc.Views.Redraw()
    print("Clipping " + ("OFF" if active else "ON"))
else:
    print("No clipping plane in this file")

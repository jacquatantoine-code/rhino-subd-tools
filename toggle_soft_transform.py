# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# toggle_soft_transform.py
# Toggle SoftTransform - silent, no rhinoscriptsyntax (loads faster)
import Rhino
import scriptcontext as sc

KEY = "soft_transform_enabled"

state = not sc.sticky.get(KEY, False)
sc.sticky[KEY] = state
Rhino.RhinoApp.RunScript("-_SoftTransform _Enable={} _Visibility=No _Enter".format("Yes" if state else "No"), False)
Rhino.RhinoApp.SetCommandPrompt("SoftTransform: {}".format("ON" if state else "OFF"))
print("SoftTransform: {}".format("ON" if state else "OFF"))

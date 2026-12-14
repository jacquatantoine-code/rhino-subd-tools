#! python3
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# CurveSymmetryWatch.py - restores CrvSym symmetry links (run it at Rhino startup).
# Keep it in the same folder as CurveSymmetry.py, or edit SCRIPT below.
# Part of rhino-subd-tools (MIT License)
import os

try:
    HERE = os.path.dirname(os.path.abspath(__file__))
except NameError:
    HERE = os.getcwd()
SCRIPT = os.path.join(HERE, "CurveSymmetry.py")

ns = {"__name__": "crvsym_lib"}
src = open(SCRIPT, encoding="utf-8").read()
exec(compile(src, "CurveSymmetry.py", "exec"), ns)
ns["install_watcher"]()

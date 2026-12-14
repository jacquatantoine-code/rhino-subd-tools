#! python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
"""
SymMove.py  -  moves symmetric SubDs (native Reflect / Radiate) without breaking them
Suggested alias: msym
Rhino keeps the symmetry plane or axis where it was set, so a regular Move
empties the part. This script:
  1. reads each part's symmetry (center, number of sectors, angle)
  2. RemoveSymmetry
  3. regular Rhino Move (pick points as usual)
  4. applies the same symmetry again at the new location
Select the parts, then run the command.
"""
import math
import Rhino
import Rhino.Geometry as G
import Rhino.Input.Custom as RIC
from Rhino.DocObjects import ObjectType

try:
    doc = __rhino_doc__
except NameError:
    import scriptcontext
    doc = scriptcontext.doc


# ---------------------------------------------------------------- reading the symmetry

class PointSet(object):
    def __init__(self, pts, tol):
        self.tol = tol
        self.c = max(tol * 4.0, 1e-9)
        self.g = {}
        for p in pts:
            self.g.setdefault(self.k(p), []).append(p)

    def k(self, p):
        c = self.c
        return (int(math.floor(p.X / c)), int(math.floor(p.Y / c)), int(math.floor(p.Z / c)))

    def has(self, p):
        kx, ky, kz = self.k(p)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for l in (-1, 0, 1):
                    for q in self.g.get((kx + i, ky + j, kz + l), ()):
                        if q.DistanceTo(p) <= self.tol:
                            return True
        return False


def rot(p, c, a):
    x, y = p.X - c.X, p.Y - c.Y
    return G.Point3d(c.X + x * math.cos(a) - y * math.sin(a), c.Y + x * math.sin(a) + y * math.cos(a), p.Z)


def mir(p, c, t):
    # mirror through the vertical plane through c, with direction t
    nx, ny = -math.sin(t), math.cos(t)
    d = (p.X - c.X) * nx + (p.Y - c.Y) * ny
    return G.Point3d(p.X - 2 * d * nx, p.Y - 2 * d * ny, p.Z)


def read_symmetry(subd):
    """(mode, n, a0 in degrees, center) in SymFix format, or None."""
    pts = [v.ControlNetPoint for v in subd.Vertices]
    if not pts:
        return None
    bb = subd.GetBoundingBox(True)
    tol = max(doc.ModelAbsoluteTolerance, bb.Diagonal.Length * 1e-5)
    ps = PointSet(pts, tol)
    c = G.Point3d(sum(p.X for p in pts) / len(pts), sum(p.Y for p in pts) / len(pts), 0)

    def ok(f):
        return all(ps.has(f(p)) for p in pts)

    n_rad = 1
    for n in range(24, 1, -1):
        if ok(lambda p, a=2 * math.pi / n: rot(p, c, a)):
            n_rad = n
            break

    # mirror plane: bisector between a vertex and a vertex with same radius and height
    a0 = None
    ref = max(pts, key=lambda p: math.hypot(p.X - c.X, p.Y - c.Y))
    r0 = math.hypot(ref.X - c.X, ref.Y - c.Y)
    th0 = math.atan2(ref.Y - c.Y, ref.X - c.X)
    tried = set()
    for q in pts:
        if abs(q.Z - ref.Z) > tol or abs(math.hypot(q.X - c.X, q.Y - c.Y) - r0) > tol:
            continue
        thq = math.atan2(q.Y - c.Y, q.X - c.X)
        for t in ((th0 + thq) / 2.0, (th0 + thq) / 2.0 + math.pi / 2.0):
            key = round(math.degrees(t) % 180.0, 4)
            if key in tried:
                continue
            tried.add(key)
            if ok(lambda p, t=t: mir(p, c, t)):
                a0 = t
                break
        if a0 is not None:
            break

    if a0 is not None and n_rad > 1:
        return ("ReflectRadiate", n_rad, math.degrees(a0) % (180.0 / n_rad), c)
    if a0 is not None:
        return ("Reflect", 1, math.degrees(a0) % 180.0, c)
    if n_rad > 1:
        return ("Radiate", n_rad, 0.0, c)
    return None


# ---------------------------------------------------------------- native symmetry (same macros as SymFix)

def apply_native(oid, mode, n, a0_deg, c):
    a0 = math.radians(a0_deg)
    vp = doc.Views.ActiveView.ActiveViewport
    old = vp.ConstructionPlane()
    xa = G.Vector3d(math.cos(a0), math.sin(a0), 0)
    ya = G.Vector3d(-math.sin(a0), math.cos(a0), 0)
    vp.SetConstructionPlane(G.Plane(G.Point3d(c.X, c.Y, 0), xa, ya))
    ok = True
    try:
        if mode in ("ReflectRadiate", "Reflect"):
            doc.Objects.UnselectAll(); doc.Objects.Select(oid)
            ok = Rhino.RhinoApp.RunScript("_Reflect _XAxis _Enter", False) and ok
        if mode == "ReflectRadiate":
            doc.Objects.UnselectAll(); doc.Objects.Select(oid)
            ok = Rhino.RhinoApp.RunScript("_Radiate %d _Enter _Enter _Enter" % n, False) and ok
        elif mode == "Radiate":
            doc.Objects.UnselectAll(); doc.Objects.Select(oid)
            ok = Rhino.RhinoApp.RunScript("_Radiate %d _Enter" % n, False) and ok
    finally:
        vp.SetConstructionPlane(old)
        doc.Objects.UnselectAll()
    return ok


def remove_symmetry(oids):
    doc.Objects.UnselectAll()
    for oid in oids:
        doc.Objects.Select(oid)
    ok = Rhino.RhinoApp.RunScript("_RemoveSymmetry", False)
    doc.Objects.UnselectAll()
    return ok


def first_point(oid):
    g = doc.Objects.FindId(oid).Geometry
    for v in g.Vertices:
        return v.ControlNetPoint
    return None


# ---------------------------------------------------------------- command

def move_symmetric(oids, move_macro=None):
    """Moves the SubDs while keeping their symmetry. move_macro=None: interactive Move."""
    infos = []
    for oid in oids:
        o = doc.Objects.FindId(oid)
        sym = read_symmetry(o.Geometry)
        infos.append((oid, sym, o.Geometry.Faces.Count))
    sym_ids = [i[0] for i in infos if i[1] is not None]
    if sym_ids:
        remove_symmetry(sym_ids)

    before = dict((oid, first_point(oid)) for oid in oids)
    doc.Objects.UnselectAll()
    for oid in oids:
        doc.Objects.Select(oid)
    Rhino.RhinoApp.RunScript(move_macro or "_Move", move_macro is None)
    doc.Objects.UnselectAll()

    report = []
    for oid, sym, nf in infos:
        if sym is None:
            report.append("part without symmetry: moved as is")
            continue
        mode, n, a0, c = sym
        p0, p1 = before[oid], first_point(oid)
        d = (p1 - p0) if (p0 is not None and p1 is not None) else G.Vector3d(0, 0, 0)
        c2 = G.Point3d(c.X + d.X, c.Y + d.Y, 0)
        apply_native(oid, mode, n, a0, c2)
        g = doc.Objects.FindId(oid).Geometry
        state = "OK" if g.Faces.Count == nf and g.IsValid else "WARNING %d faces instead of %d" % (g.Faces.Count, nf)
        report.append("%s %s : %s" % (mode, ("x%d" % n) if mode != "Reflect" else "", state))
    return report


def main():
    go = RIC.GetObject()
    go.SetCommandPrompt("Symmetric SubDs to move")
    go.GeometryFilter = ObjectType.SubD
    go.EnablePreSelect(True, True)
    go.GetMultiple(1, 0)
    if go.CommandResult() != Rhino.Commands.Result.Success:
        return
    oids = [go.Object(i).ObjectId for i in range(go.ObjectCount)]
    for line in move_symmetric(oids):
        print("SymMove: " + line)
    doc.Views.Redraw()


if __name__ == "__main__":
    main()

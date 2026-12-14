# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
"""
AlignPoints.py  -  suggested alias "ap"
Aligns points on the line between the first and the last one.
- Control points (PointsOn), even spread over several curves end to end:
  the ends are the 2 points farthest apart (overlapping points count as one),
  the others are projected onto the line.
- Point objects: same.
The end points do not move.
"""
import Rhino
import scriptcontext as sc

def farthest_line(pts):
    best = (0, 0, -1.0)
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            d = pts[i].DistanceTo(pts[j])
            if d > best[2]:
                best = (i, j, d)
    return Rhino.Geometry.Line(pts[best[0]], pts[best[1]]), best[2]

def project(line, pt):
    return line.PointAt(line.ClosestParameter(pt))

def align_grips(doc, grips):
    tol = doc.ModelAbsoluteTolerance
    infos = [(g.OwnerId, g.Index, g.CurrentLocation) for g in grips]
    line, d = farthest_line([p for _, _, p in infos])
    if d < tol:
        return 0
    a, b = line.From, line.To
    todo = {}
    for oid, idx, p in infos:
        if p.DistanceTo(a) < tol or p.DistanceTo(b) < tol:
            continue
        todo.setdefault(oid, []).append((idx, project(line, p)))
    moved = 0
    for oid, lst in todo.items():
        obj = doc.Objects.FindId(oid)
        geo = obj.Geometry
        if isinstance(geo, Rhino.Geometry.Curve):
            nc = geo.ToNurbsCurve()
            for idx, np in lst:
                w = nc.Points[idx].Weight
                nc.Points.SetPoint(idx, np, w)
                moved += 1
            grips_on = obj.GripsOn
            doc.Objects.Replace(oid, nc)
            if grips_on:
                doc.Objects.FindId(oid).GripsOn = True
        else:
            # surfaces etc.: through their grips
            gs = dict((g.Index, g) for g in obj.GetGrips())
            for idx, np in lst:
                gs[idx].CurrentLocation = np
                moved += 1
            doc.Objects.GripUpdate(obj, True)
    return moved

def align_points(doc, objs):
    pts = [o.Geometry.Location for o in objs]
    line, d = farthest_line(pts)
    if d < doc.ModelAbsoluteTolerance:
        return 0
    moved = 0
    for o, p in zip(objs, pts):
        if p.DistanceTo(line.From) < 1e-9 or p.DistanceTo(line.To) < 1e-9:
            continue
        doc.Objects.Replace(o.Id, project(line, p))
        moved += 1
    return moved

def main(doc=None):
    doc = doc or sc.doc
    sel = list(doc.Objects.GetSelectedObjects(False, True))
    sel = [o for o in sel if isinstance(o, (Rhino.DocObjects.GripObject, Rhino.DocObjects.PointObject))]
    if len(sel) < 3:
        go = Rhino.Input.Custom.GetObject()
        go.SetCommandPrompt("Control points or points to align (3 minimum)")
        go.GeometryFilter = (Rhino.DocObjects.ObjectType.Grip |
                             Rhino.DocObjects.ObjectType.Point)
        go.GetMultiple(3, 0)
        if go.CommandResult() != Rhino.Commands.Result.Success:
            return
        sel = [go.Object(i).Object() for i in range(go.ObjectCount)]
    grips = [o for o in sel if isinstance(o, Rhino.DocObjects.GripObject)]
    pts = [o for o in sel if isinstance(o, Rhino.DocObjects.PointObject)]
    n = 0
    if len(grips) >= 3:
        n += align_grips(doc, grips)
    if len(pts) >= 3:
        n += align_points(doc, pts)
    doc.Views.Redraw()
    print("AlignPoints: %d point(s) aligned" % n)

if __name__ == "__main__":
    main()

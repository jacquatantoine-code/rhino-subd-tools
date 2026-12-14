#! python3
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# FlattenSubD.py - Rhino 8/9 - flattens SubD components (suggested alias: fl)
# Select SubD faces, edges or vertices (Ctrl+Shift+click), then run fl.
# The first selected component is the reference:
#   face   -> plane of this face
#   edge   -> plane containing this edge, best fit to the other points
#   vertex -> best-fit plane through all points, passing through this vertex
# All other vertices are projected onto this plane, even across several SubDs.
# The first selected component is tracked once fl has run once in the session.
# If it is unknown (fl not run yet since Rhino started): average plane.
# Ctrl+Z to undo.

import Rhino
import Rhino.Geometry as G
import Rhino.Input.Custom as RIC
import scriptcontext as sc

CT = G.ComponentIndexType
FACE, EDGE, VERT = int(CT.SubdFace), int(CT.SubdEdge), int(CT.SubdVertex)
KEY = "FlattenSubD_order"
KEY_H = "FlattenSubD_handlers"


# ---------- reference tracking (first selected component) ----------
# Lightweight: only the first selected component is stored.
# Once it is known, the listener does nothing (no slowdown
# when selecting or moving many faces).

def _key(ci):
    return (int(ci.ComponentIndexType), ci.Index)


KEY_REF = "FlattenSubD_ref"
KEY_H2 = "FlattenSubD_handlers2"


def _detach_old():
    old = sc.sticky.get(KEY_H)
    if old:
        try:
            Rhino.RhinoDoc.SelectObjects -= old[0]
            Rhino.RhinoDoc.DeselectObjects -= old[0]
            Rhino.RhinoDoc.DeselectAllObjects -= old[1]
        except Exception:
            pass
        del sc.sticky[KEY_H]
    sc.sticky[KEY] = []


def install_tracker():
    _detach_old()
    prev = sc.sticky.get(KEY_H2)
    if prev:
        # always replace the listeners (in case the script was updated)
        try:
            Rhino.RhinoDoc.SelectObjects -= prev[0]
            Rhino.RhinoDoc.DeselectObjects -= prev[1]
            Rhino.RhinoDoc.DeselectAllObjects -= prev[2]
        except Exception:
            pass

    def on_sel(sender, e):
        try:
            ref = sc.sticky.get(KEY_REF)
            if ref is None:
                for obj in e.RhinoObjects:
                    if obj.ObjectType != Rhino.DocObjects.ObjectType.SubD:
                        continue
                    cur = obj.GetSelectedSubObjects()
                    if cur:
                        sc.sticky[KEY_REF] = (str(obj.Id), _key(cur[0]))
                        return
        except Exception:
            pass

    def on_desel(sender, e):
        try:
            ref = sc.sticky.get(KEY_REF)
            if ref is None:
                return
            for obj in e.RhinoObjects:
                if str(obj.Id) != ref[0]:
                    continue
                ci = Rhino.Geometry.ComponentIndex(Rhino.Geometry.ComponentIndexType(ref[1][0]), ref[1][1])
                if not obj.IsSubObjectSelected(ci):
                    sc.sticky[KEY_REF] = None
                return
        except Exception:
            pass

    def on_all(sender, e):
        sc.sticky[KEY_REF] = None

    Rhino.RhinoDoc.SelectObjects += on_sel
    Rhino.RhinoDoc.DeselectObjects += on_desel
    Rhino.RhinoDoc.DeselectAllObjects += on_all
    sc.sticky[KEY_H2] = (on_sel, on_desel, on_all)


# ---------- geometry ----------

def face_normal(face):
    """Normal of the control net face (Newell), weighted by area."""
    n = G.Vector3d(0, 0, 0)
    pts = [face.VertexAt(i).ControlNetPoint for i in range(face.VertexCount)]
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        n.X += (a.Y - b.Y) * (a.Z + b.Z)
        n.Y += (a.Z - b.Z) * (a.X + b.X)
        n.Z += (a.X - b.X) * (a.Y + b.Y)
    return n


def centroid(pts):
    k = float(len(pts))
    return G.Point3d(sum(p.X for p in pts) / k, sum(p.Y for p in pts) / k,
                     sum(p.Z for p in pts) / k)


def fit_normal(pts, face_sum):
    if face_sum.Length > 1e-9:
        n = G.Vector3d(face_sum)
        n.Unitize()
        return n
    if len(pts) < 3:
        return None
    res, pl = G.Plane.FitPlaneToPoints(pts)
    if res == G.PlaneFitResult.Failure:
        return None
    return pl.ZAxis


def reference_plane(subd, t, idx, pts, face_sum):
    if t == FACE:
        f = subd.Faces.Find(idx)
        n = face_normal(f)
        if n.Length < 1e-9:
            return None
        n.Unitize()
        return G.Plane(centroid([f.VertexAt(i).ControlNetPoint
                                 for i in range(f.VertexCount)]), n)
    n = fit_normal(pts, face_sum)
    if n is None:
        return None
    if t == EDGE:
        e = subd.Edges.Find(idx)
        a, b = e.VertexFrom.ControlNetPoint, e.VertexTo.ControlNetPoint
        d = b - a
        if d.Length < 1e-12:
            return None
        d.Unitize()
        n = n - d * (n * d)          # normal perpendicular to the edge
        if n.Length < 1e-9:
            return None
        n.Unitize()
        return G.Plane(a, n)
    if t == VERT:
        return G.Plane(subd.Vertices.Find(idx).ControlNetPoint, n)
    return None


# ---------- selection ----------

def preselected(doc):
    items = []
    for obj in doc.Objects:
        if obj.ObjectType != Rhino.DocObjects.ObjectType.SubD:
            continue
        for c in (obj.GetSelectedSubObjects() or []):
            items.append((obj.Id, _key(c)))
    if not items:
        return items, False
    ref = sc.sticky.get(KEY_REF)
    if ref is not None:
        for i, it in enumerate(items):
            if str(it[0]) == ref[0] and it[1] == ref[1]:
                return [it] + items[:i] + items[i + 1:], True
    return items, False


def pick():
    go = RIC.GetObject()
    go.SetCommandPrompt("SubD faces, edges or vertices to flatten, reference first (Ctrl+Shift+click)")
    go.GeometryFilter = Rhino.DocObjects.ObjectType.SubD
    go.SubObjectSelect = True
    go.EnablePreSelect(False, True)
    go.GetMultiple(1, 0)
    if go.CommandResult() != Rhino.Commands.Result.Success:
        return []
    items = []
    for i in range(go.ObjectCount):
        ref = go.Object(i)
        items.append((ref.ObjectId, _key(ref.GeometryComponentIndex)))
    return items


# ---------- flattening ----------

def flatten(doc, items, ordered):
    subds, vids = {}, {}
    face_sum = G.Vector3d(0, 0, 0)
    valid = []
    for oid, (t, idx) in items:
        if t not in (FACE, EDGE, VERT):
            continue
        if oid not in subds:
            obj = doc.Objects.FindId(oid)
            g = obj.Geometry.Duplicate() if obj else None
            if not isinstance(g, G.SubD):
                continue
            subds[oid] = g
            vids[oid] = set()
        s = subds[oid]
        if t == VERT:
            if s.Vertices.Find(idx) is None:
                continue
            vids[oid].add(idx)
        elif t == EDGE:
            e = s.Edges.Find(idx)
            if e is None:
                continue
            vids[oid].update((e.VertexFrom.Id, e.VertexTo.Id))
        else:
            f = s.Faces.Find(idx)
            if f is None:
                continue
            vids[oid].update(f.VertexAt(k).Id for k in range(f.VertexCount))
            face_sum += face_normal(f)
        valid.append((oid, t, idx))

    if not valid:
        print("Flatten: select SubD faces/edges/vertices (Ctrl+Shift+click)")
        return 0

    pts = [subds[o].Vertices.Find(v).ControlNetPoint
           for o in vids for v in vids[o]]

    if ordered:
        oid, t, idx = valid[0]
        plane = reference_plane(subds[oid], t, idx, pts, face_sum)
        mode = {FACE: "face", EDGE: "edge", VERT: "vertex"}[t]
    else:
        n = fit_normal(pts, face_sum)
        plane = G.Plane(centroid(pts), n) if n is not None else None
        mode = "average plane (selection order unknown)"

    if plane is None:
        print("Flatten: could not define a plane (points aligned?)")
        return 0

    done = 0
    for o, s in subds.items():
        for v in vids[o]:
            vx = s.Vertices.Find(v)
            vx.ControlNetPoint = plane.ClosestPoint(vx.ControlNetPoint)
        s.ClearEvaluationCache()
        s.UpdateAllTagsAndSectorCoefficients()
        if doc.Objects.Replace(o, s):
            done += 1
    doc.Views.Redraw()
    print("Flatten: {} object(s) flattened, reference: {}".format(done, mode))
    return done


def main():
    install_tracker()
    doc = sc.doc
    items, ordered = preselected(doc)
    if not items:
        items, ordered = pick(), True
        if not items:
            return
    flatten(doc, items, ordered)
    sc.sticky[KEY_REF] = None


if __name__ == "__main__":
    main()

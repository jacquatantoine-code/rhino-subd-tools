# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
"""
Interactive Shrink/Fatten for SubD (Rhino 8/9), like Alt+S in Blender
1. Select a whole SubD, subobjects (Ctrl+Shift) or grips (F10).
2. Run the script and move the mouse (constrained along the average normal).
3. Left click to confirm, Esc to cancel.

Optimizations: works by vertex Id (direct lookup, no nested loops over
all vertices), face normals cached, preview drawn in a single call.
"""
import Rhino
import scriptcontext as sc
import System.Drawing

RG = Rhino.Geometry
CIT = RG.ComponentIndexType


def _edge_vertices(edge):
    try:
        return [edge.VertexFrom, edge.VertexTo]
    except Exception:
        out = []
        for k in (0, 1):
            try:
                out.append(edge.VertexAt(k))
            except Exception:
                pass
        return out


def _face_vertices(face):
    out = []
    try:
        for k in range(face.VertexCount):
            out.append(face.VertexAt(k))
        return out
    except Exception:
        pass
    try:
        for k in range(face.EdgeCount):
            out.extend(_edge_vertices(face.EdgeAt(k)))
    except Exception:
        pass
    return out


def get_selection():
    """Returns (obj_id, subd, set of vertex Ids)."""
    doc_obj = None
    subd = None
    ids = set()
    partial = False

    for obj in sc.doc.Objects.GetSelectedObjects(False, True):
        # Grips F10
        if obj.ObjectType == Rhino.DocObjects.ObjectType.Grip:
            owner = sc.doc.Objects.FindId(obj.OwnerId)
            if owner is None or not isinstance(owner.Geometry, RG.SubD):
                continue
            if doc_obj is None:
                doc_obj, subd = owner, owner.Geometry
                verts = list(subd.Vertices)
            if owner.Id != doc_obj.Id:
                continue
            partial = True
            if 0 <= obj.Index < len(verts):
                ids.add(verts[obj.Index].Id)
            continue

        if not isinstance(obj.Geometry, RG.SubD):
            continue
        if doc_obj is None:
            doc_obj, subd = obj, obj.Geometry
        if obj.Id != doc_obj.Id:
            continue

        comps = obj.GetSelectedSubObjects()
        if not comps:
            continue
        partial = True
        for ci in comps:
            t = ci.ComponentIndexType
            if t == CIT.SubdVertex:
                ids.add(ci.Index)
            elif t == CIT.SubdEdge:
                e = subd.Edges.Find(ci.Index)
                if e:
                    for v in _edge_vertices(e):
                        if v:
                            ids.add(v.Id)
            elif t == CIT.SubdFace:
                f = subd.Faces.Find(ci.Index)
                if f:
                    for v in _face_vertices(f):
                        if v:
                            ids.add(v.Id)

    if subd is not None and not partial:
        ids = set(v.Id for v in subd.Vertices)

    if doc_obj is None or not ids:
        return None, None, None
    return doc_obj.Id, subd, ids


def _face_normal(face, cache):
    n = cache.get(face.Id)
    if n is not None:
        return n
    pts = [v.ControlNetPoint for v in _face_vertices(face)]
    n = RG.Vector3d.Zero
    c = len(pts)
    for i in range(c):  # Newell
        a, b = pts[i], pts[(i + 1) % c]
        n += RG.Vector3d((a.Y - b.Y) * (a.Z + b.Z),
                         (a.Z - b.Z) * (a.X + b.X),
                         (a.X - b.X) * (a.Y + b.Y))
    if n.Length > 0:
        n.Unitize()
    cache[face.Id] = n
    return n


def _vertex_normal(v, cache):
    n = RG.Vector3d.Zero
    try:
        for k in range(v.FaceCount):
            n += _face_normal(v.FaceAt(k), cache)
    except Exception:
        pass
    if n.Length > 0:
        n.Unitize()
        return n
    return RG.Vector3d.ZAxis


def _set_point(subd, vid, pt):
    v = subd.Vertices.Find(vid)
    if v is None:
        return
    try:
        v.ControlNetPoint = pt
        return
    except Exception:
        pass
    try:
        v.SetControlNetPoint(pt, True)
    except Exception:
        pass


def shrink_fatten_interactive():
    obj_id, subd, ids = get_selection()
    if subd is None:
        print("Select a SubD or vertices/edges/faces before running the script.")
        return

    cache = {}
    vids, base, norms = [], [], []
    for vid in ids:
        v = subd.Vertices.Find(vid)
        if v is None:
            continue
        vids.append(vid)
        base.append(v.ControlNetPoint)
        norms.append(_vertex_normal(v, cache))
    if not vids:
        return

    count = len(base)
    center = RG.Point3d(sum(p.X for p in base) / count,
                        sum(p.Y for p in base) / count,
                        sum(p.Z for p in base) / count)
    axis = RG.Vector3d.Zero
    for n in norms:
        axis += n
    if axis.Length > 0:
        axis.Unitize()
    else:
        axis = RG.Vector3d.ZAxis

    state = {"dist": 0.0}
    color = System.Drawing.Color.FromArgb(255, 60, 200, 60)
    style = Rhino.Display.PointStyle.RoundSimple
    idx = range(count)

    gp = Rhino.Input.Custom.GetPoint()
    gp.SetCommandPrompt("Move the mouse, left click to confirm")
    gp.SetBasePoint(center, True)
    gp.Constrain(RG.Line(center - axis * 1e6, center + axis * 1e6))
    gp.PermitObjectSnap(False)

    def on_draw(sender, e):
        d = (e.CurrentPoint - center) * axis
        state["dist"] = d
        pts = [base[i] + norms[i] * d for i in idx]
        try:
            e.Display.DrawPoints(pts, style, 5, color)
        except Exception:
            for p in pts:
                e.Display.DrawPoint(p, style, 5, color)
        e.Display.DrawLine(center, center + axis * d, color)

    gp.DynamicDraw += on_draw
    if gp.Get() != Rhino.Input.GetResult.Point:
        return

    d = state["dist"]
    edited = subd.DuplicateSubD()
    for i in idx:
        _set_point(edited, vids[i], base[i] + norms[i] * d)
    try:
        edited.ClearEvaluationCache()
    except Exception:
        pass
    edited.UpdateAllTagsAndSectors()
    sc.doc.Objects.Replace(obj_id, edited)
    sc.doc.Views.Redraw()


if __name__ == "__main__":
    shrink_fatten_interactive()

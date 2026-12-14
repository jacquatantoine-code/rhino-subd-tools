#! python3
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# SubDCircle.py  -  turns a SubD loop into a perfect circle (like LoopTools Circle in Blender)
# Suggested alias: cir
#
# Accepted selection (preselected or picked):
#   - SubD edges forming one or more closed loops
#   - SubD faces: the outline of the selected area is used
#   - vertices, if that is what you selected
# Options :
#   Radius    Auto = average radius of the loop, otherwise a fixed value
#   Regular   Yes = evenly spaced vertices, No = each vertex keeps its angle
#   Planar    Yes = the loop is flattened onto its average plane (perfect circle)
# Enter to confirm, Esc to cancel.

import math
import System
import Rhino
import Rhino.Geometry as G
import Rhino.Input.Custom as RIC
from Rhino.DocObjects import ObjectType
from Rhino.Geometry import ComponentIndexType as CIT

try:
    doc = __rhino_doc__
except NameError:
    import scriptcontext
    doc = scriptcontext.doc


# ---------------------------------------------------------------- selection

def selected_components():
    """{object id: [ComponentIndex, ...]} for SubDs with selected subobjects."""
    out = {}
    for o in doc.Objects.GetObjectList(ObjectType.SubD):
        cis = o.GetSelectedSubObjects()
        if cis:
            out[o.Id] = list(cis)
    return out


def pick_components():
    go = RIC.GetObject()
    go.SetCommandPrompt("Select the edges (or faces) of the loop to make circular")
    go.GeometryFilter = ObjectType.SubD | ObjectType.EdgeFilter | ObjectType.MeshEdge | ObjectType.MeshFace
    go.SubObjectSelect = True
    go.EnablePreSelect(False, True)
    go.DeselectAllBeforePostSelect = False
    go.GetMultiple(1, 0)
    if go.CommandResult() != Rhino.Commands.Result.Success:
        return {}
    out = {}
    for i in range(go.ObjectCount):
        r = go.Object(i)
        o = r.Object()
        if o is None or not isinstance(o.Geometry, G.SubD):
            continue
        out.setdefault(o.Id, []).append(r.GeometryComponentIndex)
    return out


# ---------------------------------------------------------------- loops

def edges_from_components(subd, cis):
    """Edges to process, from selected edges, faces or vertices."""
    edge_ids = set()
    face_ids = set()
    vert_ids = set()
    for ci in cis:
        t = ci.ComponentIndexType
        if t == CIT.SubdEdge:
            edge_ids.add(ci.Index)
        elif t == CIT.SubdFace:
            face_ids.add(ci.Index)
        elif t == CIT.SubdVertex:
            vert_ids.add(ci.Index)

    edges = []
    for i in edge_ids:
        e = subd.Edges.Find(System.UInt32(i))
        if e is not None:
            edges.append(e)

    if face_ids:
        # outline of the face area: edges touching exactly one selected face
        count = {}
        ref = {}
        for i in face_ids:
            f = subd.Faces.Find(System.UInt32(i))
            if f is None:
                continue
            for k in range(f.EdgeCount):
                e = f.EdgeAt(k)
                count[e.Id] = count.get(e.Id, 0) + 1
                ref[e.Id] = e
        edges += [ref[i] for i, c in count.items() if c == 1 and i not in edge_ids]

    if vert_ids and not edges:
        # vertices only: edges with both vertices selected
        seen = set()
        for i in vert_ids:
            v = subd.Vertices.Find(System.UInt32(i))
            if v is None:
                continue
            for k in range(v.EdgeCount):
                e = v.EdgeAt(k)
                if e.Id in seen:
                    continue
                if e.VertexFrom.Id in vert_ids and e.VertexTo.Id in vert_ids:
                    edges.append(e)
                    seen.add(e.Id)
    return edges


def order_loops(edges):
    """Sorts the edges into ordered vertex loops. Returns (closed loops, number of open chains)."""
    adj = {}
    verts = {}
    for e in edges:
        a, b = e.VertexFrom, e.VertexTo
        verts[a.Id] = a
        verts[b.Id] = b
        adj.setdefault(a.Id, []).append(b.Id)
        adj.setdefault(b.Id, []).append(a.Id)

    used = set()
    loops = []
    open_chains = 0
    for start in list(adj.keys()):
        if start in used:
            continue
        # connected component
        comp = []
        stack = [start]
        used.add(start)
        while stack:
            v = stack.pop()
            comp.append(v)
            for w in adj[v]:
                if w not in used:
                    used.add(w)
                    stack.append(w)
        if any(len(adj[v]) != 2 for v in comp):
            open_chains += 1
            continue
        order = [comp[0]]
        prev = None
        cur = comp[0]
        while True:
            nxt = adj[cur][0] if adj[cur][0] != prev else adj[cur][1]
            if nxt == order[0]:
                break
            order.append(nxt)
            prev, cur = cur, nxt
        loops.append([verts[i] for i in order])
    return loops, open_chains


# ---------------------------------------------------------------- circle

def fit_circle(pts):
    n = len(pts)
    c = G.Point3d(0, 0, 0)
    for p in pts:
        c += p
    c /= n
    N = G.Vector3d(0, 0, 0)
    for i in range(n):
        p, q = pts[i], pts[(i + 1) % n]
        N += G.Vector3d((p.Y - q.Y) * (p.Z + q.Z), (p.Z - q.Z) * (p.X + q.X), (p.X - q.X) * (p.Y + q.Y))
    if not N.Unitize():
        ok, plane = G.Plane.FitPlaneToPoints(pts)
        N = plane.Normal
    plane = G.Plane(c, N)
    r = 0.0
    for p in pts:
        q = plane.ClosestPoint(p)
        r += q.DistanceTo(c)
    r /= n
    return plane, r


def circle_points(pts, radius=None, regular=True, flat=True):
    n = len(pts)
    plane, r_fit = fit_circle(pts)
    r = radius if radius else r_fit
    out = []
    # angle of each vertex in the plane (Newell gives the loop direction)
    angs = []
    for p in pts:
        ok, u, v = plane.ClosestParameter(p)
        angs.append(math.atan2(v, u))
    if regular:
        # best start angle: circular mean of the offsets from an even spacing
        sx = sy = 0.0
        for i, a in enumerate(angs):
            d = a - 2.0 * math.pi * i / n
            sx += math.cos(d)
            sy += math.sin(d)
        a0 = math.atan2(sy, sx)
        angs = [a0 + 2.0 * math.pi * i / n for i in range(n)]
    for i, p in enumerate(pts):
        a = angs[i]
        q = plane.PointAt(r * math.cos(a), r * math.sin(a))
        if not flat:
            h = (p - plane.Origin) * plane.Normal
            q += plane.Normal * h
        out.append(q)
    return out, plane, r_fit


# ---------------------------------------------------------------- preview

class CirclePreview(Rhino.Display.DisplayConduit):
    def __init__(self):
        super().__init__()
        self.polys = []

    def CalculateBoundingBox(self, e):
        for pl in self.polys:
            e.IncludeBoundingBox(pl.BoundingBox)

    def DrawForeground(self, e):
        col = System.Drawing.Color.FromArgb(255, 140, 0)
        for pl in self.polys:
            e.Display.DrawPolyline(pl, col, 2)
            for p in pl:
                e.Display.DrawPoint(p, Rhino.Display.PointStyle.RoundSimple, 5, col)


# ---------------------------------------------------------------- command

def main():
    comps = selected_components()
    if not comps:
        comps = pick_components()
    if not comps:
        return

    jobs = []   # (object, duplicated subd, [loops])
    skipped = 0
    for oid, cis in comps.items():
        o = doc.Objects.FindId(oid)
        subd = o.Geometry.Duplicate()
        edges = edges_from_components(subd, cis)
        loops, open_chains = order_loops(edges)
        skipped += open_chains
        loops = [L for L in loops if len(L) >= 3]
        if loops:
            jobs.append((o, subd, loops))
    if skipped:
        print("%d open selection(s) skipped: a closed loop is required." % skipped)
    if not jobs:
        print("No closed loop in the selection.")
        return

    radius = 0.0      # 0 = auto
    regular = True
    flat = True
    conduit = CirclePreview()
    conduit.Enabled = True
    try:
        while True:
            polys = []
            r_info = []
            for o, subd, loops in jobs:
                for L in loops:
                    pts = [v.ControlNetPoint for v in L]
                    new, plane, r_fit = circle_points(pts, radius or None, regular, flat)
                    polys.append(G.Polyline(new + [new[0]]))
                    r_info.append(r_fit)
            conduit.polys = polys
            doc.Views.Redraw()

            gopt = RIC.GetOption()
            if radius:
                txt = "radius %.3f" % radius
            else:
                txt = "auto radius %.3f" % r_info[0] if len(r_info) == 1 else "auto radius"
            gopt.SetCommandPrompt("SubD circle (%d loop(s), %s). Enter to confirm" % (len(polys), txt))
            gopt.AcceptNothing(True)
            o_r = RIC.OptionDouble(radius if radius else (r_info[0] if len(r_info) == 1 else 0.0), 0.0, 1e9)
            o_reg = RIC.OptionToggle(regular, "No", "Yes")
            o_flat = RIC.OptionToggle(flat, "No", "Yes")
            gopt.AddOptionDouble("Radius", o_r)
            i_auto = gopt.AddOption("AutoRadius")
            gopt.AddOptionToggle("Regular", o_reg)
            gopt.AddOptionToggle("Planar", o_flat)
            res = gopt.Get()
            if res == Rhino.Input.GetResult.Option:
                regular = o_reg.CurrentValue
                flat = o_flat.CurrentValue
                if gopt.OptionIndex() == i_auto:
                    radius = 0.0
                else:
                    radius = o_r.CurrentValue
                continue
            if res == Rhino.Input.GetResult.Nothing:
                break
            return
    finally:
        conduit.Enabled = False
        doc.Views.Redraw()

    n_loops = 0
    for o, subd, loops in jobs:
        for L in loops:
            pts = [v.ControlNetPoint for v in L]
            new, _, _ = circle_points(pts, radius or None, regular, flat)
            for v, p in zip(L, new):
                v.SetControlNetPoint(p, False)
            n_loops += 1
        subd.ClearEvaluationCache()
        subd.UpdateSurfaceMeshCache(True)
        doc.Objects.Replace(o.Id, subd)
    doc.Views.Redraw()
    print("SubD circle: %d loop(s) made circular." % n_loops)


if __name__ == "__main__":
    main()

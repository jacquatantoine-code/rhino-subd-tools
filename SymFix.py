#! python 3
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# SymFix.py - Cleans a SubD and (re)applies a clean native Rhino symmetry (Reflect / Radiate)
# Part of rhino-subd-tools (MIT License). Suggested alias: symfix
#  1. removes the old symmetry (the part is rebuilt)
#  2. symmetry center of your choice: center of the part (default, the part does not move),
#     world origin, or a picked point
#  3. welds duplicate vertices (< Tolerance)
#  4. removes "split" edges (2-edge vertices in the middle of an edge -> n-gons)
#  5. snaps exactly onto the symmetry planes / axis (through the chosen center)
#     the vertices closer than Tolerance
#  6. flags vertices in the "danger zone" (that Rhino would merge on its own)
#  7. runs native Reflect + Radiate again (tested macros), CPlane restored afterwards
import Rhino, System, math
import Rhino.Geometry as G
import Rhino.Input.Custom as RIC
import scriptcontext as sc

MODES = ["ReflectRadiate", "Reflect", "Radiate"]
CENTRES = ["Part", "Origin", "Point"]

# ---------------------------------------------------------------- data
def read_subd(sd):
    idx = {}; pts = []
    for v in sd.Vertices:
        idx[v.Id] = len(pts); pts.append(G.Point3d(v.ControlNetPoint))
    faces = [[idx[f.VertexAt(i).Id] for i in range(f.VertexCount)] for f in sd.Faces]
    creases = [(idx[e.VertexFrom.Id], idx[e.VertexTo.Id]) for e in sd.Edges
               if e.Tag == G.SubDEdgeTag.Crease and e.FaceCount == 2]
    return pts, faces, creases

def build_subd(pts, faces, creases):
    m = G.Mesh()
    for p in pts: m.Vertices.Add(p)
    for f in faces:
        if len(f) == 3: m.Faces.AddFace(f[0], f[1], f[2])
        elif len(f) == 4: m.Faces.AddFace(f[0], f[1], f[2], f[3])
        else:
            fi = [m.Faces.AddFace(f[0], f[k], f[k + 1]) for k in range(1, len(f) - 1)]
            m.Ngons.AddNgon(G.MeshNgon.Create(System.Collections.Generic.List[int](f), System.Collections.Generic.List[int](fi)))
    m.Normals.ComputeNormals()
    te = m.TopologyEdges; tv = m.TopologyVertices; eids = []
    for a, b in creases:
        e = te.GetEdgeIndex(tv.TopologyVertexIndex(a), tv.TopologyVertexIndex(b))
        if e >= 0: eids.append(e)
    if eids: m.UnweldEdge(System.Collections.Generic.List[int](eids), True)
    return G.SubD.CreateFromMesh(m, G.SubDCreationOptions.InteriorCreases)

def compact(pts, faces, creases):
    used = sorted(set(v for f in faces for v in f)); ni = {o: k for k, o in enumerate(used)}
    return ([pts[o] for o in used], [[ni[v] for v in f] for f in faces],
            [(ni[a], ni[b]) for a, b in creases if a in ni and b in ni and a != b])

def clean_face(f):
    out = []
    for v in f:
        if not out or out[-1] != v: out.append(v)
    while len(out) > 1 and out[0] == out[-1]: out.pop()
    return out

# ---------------------------------------------------------------- steps
def merge_by_distance(pts, faces, creases, tol):
    n = len(pts); parent = list(range(n))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i
    tree = G.RTree()
    for i, p in enumerate(pts): tree.Insert(p, i)
    for i, p in enumerate(pts):
        hits = []
        tree.Search(G.Sphere(p, tol), lambda s, e: hits.append(e.Id))
        for j in hits:
            if j != i and pts[i].DistanceTo(pts[j]) <= tol:
                a, b = find(i), find(j)
                if a != b: parent[b] = a
    groups = {}
    for i in range(n): groups.setdefault(find(i), []).append(i)
    merged = 0
    for r, g in groups.items():
        if len(g) > 1:
            c = G.Point3d(0, 0, 0)
            for i in g: c += pts[i]
            pts[r] = c / len(g); merged += len(g) - 1
    rep = [find(i) for i in range(n)]
    nf = []; dropped = 0
    for f in faces:
        f2 = clean_face([rep[v] for v in f])
        if len(f2) < 3 or len(set(f2)) != len(f2): dropped += 1; continue
        nf.append(f2)
    nc = [(rep[a], rep[b]) for a, b in creases if rep[a] != rep[b]]
    return pts, nf, nc, merged, dropped

def remove_split_vertices(pts, faces, creases):
    """Vertex touching only 2 edges (edge split in two) -> removed."""
    removed = 0
    while True:
        nbr = {}; edge_faces = {}
        for fi, f in enumerate(faces):
            for k in range(len(f)):
                a, b = f[k], f[(k + 1) % len(f)]
                nbr.setdefault(a, set()).add(b); nbr.setdefault(b, set()).add(a)
                key = (min(a, b), max(a, b)); edge_faces[key] = edge_faces.get(key, 0) + 1
        bad = set()
        for v, ns in nbr.items():
            if len(ns) == 2:
                a, b = list(ns)
                if edge_faces.get((min(a, v), max(a, v)), 0) == 2 and edge_faces.get((min(b, v), max(b, v)), 0) == 2:
                    bad.add(v)
        if not bad: break
        newf = []
        for f in faces:
            f2 = [v for v in f if v not in bad]
            if len(f2) >= 3: newf.append(f2)
        # creases: a-v-b -> a-b
        cmap = {}
        for a, b in creases:
            cmap.setdefault(a, []).append(b); cmap.setdefault(b, []).append(a)
        nc = [(a, b) for a, b in creases if a not in bad and b not in bad]
        for v in bad:
            ends = [x for x in cmap.get(v, []) if x not in bad]
            if len(ends) == 2: nc.append((ends[0], ends[1]))
        faces, creases = newf, nc
        removed += len(bad)
    return faces, creases, removed

def sym_planes(mode, n, a0):
    if mode == "Radiate": return []
    if mode == "Reflect": return [a0]
    return [a0 + k * math.pi / n for k in range(n)]

def snap(pts, planes, use_axis, tol, danger, c):
    """Vertical planes and Z axis through the center c (XY)."""
    snapped = 0; dang = []
    for i, p in enumerate(pts):
        dx, dy = p.X - c.X, p.Y - c.Y
        r = math.hypot(dx, dy)
        if use_axis and r <= tol:
            if r > 1e-12: snapped += 1
            pts[i] = G.Point3d(c.X, c.Y, p.Z); continue
        best = None
        for t in planes:
            nx, ny = -math.sin(t), math.cos(t)
            d = dx * nx + dy * ny
            if best is None or abs(d) < abs(best[0]): best = (d, nx, ny)
        if best is None: continue
        d, nx, ny = best
        if abs(d) <= tol:
            if abs(d) > 1e-12: snapped += 1
            pts[i] = G.Point3d(p.X - d * nx, p.Y - d * ny, p.Z)
        elif abs(d) < danger:
            dang.append(i)
    return snapped, dang

# ---------------------------------------------------------------- native symmetry
def apply_native(doc, oid, mode, n, a0, c):
    view = doc.Views.ActiveView
    vp = view.ActiveViewport
    old = vp.ConstructionPlane()
    xa = G.Vector3d(math.cos(a0), math.sin(a0), 0); ya = G.Vector3d(-math.sin(a0), math.cos(a0), 0)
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
        doc.Views.Redraw()
    return ok

# ---------------------------------------------------------------- process
def process(doc, obj, p, picked=None):
    oid = obj.Id
    sd = obj.Geometry
    pts, faces, creases = read_subd(sd)
    rep = []
    # symmetry center: the part is never moved
    if p["centre"] == "Origin":
        c = G.Point3d(0, 0, 0)
    elif p["centre"] == "Point" and picked is not None:
        c = G.Point3d(picked.X, picked.Y, 0)
    else:
        bb = sd.GetBoundingBox(False)
        c = G.Point3d((bb.Min.X + bb.Max.X) / 2.0, (bb.Min.Y + bb.Max.Y) / 2.0, 0)
    rep.append("symmetry center (%.3f, %.3f)" % (c.X, c.Y))
    pts, faces, creases, merged, dropped = merge_by_distance(pts, faces, creases, p["tol"])
    faces, creases, splits = remove_split_vertices(pts, faces, creases)
    pts, faces, creases = compact(pts, faces, creases)
    a0 = math.radians(p["a0"])
    bb = sd.GetBoundingBox(True); diag = bb.Diagonal.Length
    danger = max(0.004 * diag, p["tol"] * 2)
    snapped, dang = snap(pts, sym_planes(p["mode"], p["n"], a0), p["mode"] != "Reflect", p["tol"], danger, c)
    ngons = sum(1 for f in faces if len(f) > 4)
    new = build_subd(pts, faces, creases)
    if new is None or not new.IsValid:
        print("SymFix: rebuild failed, nothing was changed."); return False
    doc.Objects.Replace(oid, new)
    ok = apply_native(doc, oid, p["mode"], p["n"], a0, c)
    rep += ["%d vertices welded" % merged, "%d split edges fixed" % splits, "%d vertices snapped to the planes" % snapped]
    if dropped: rep.append("%d degenerate faces removed" % dropped)
    if ngons: rep.append("WARNING %d n-gons left" % ngons)
    print("SymFix: " + ", ".join(rep) + (". %s symmetry applied." % p["mode"] if ok else ". Symmetry NOT applied (macro interrupted)."))
    if dang:
        print("SymFix: %d vertices are close to a plane (< %.1f mm) but not on it: Rhino may merge them. They are highlighted." % (len(dang), danger))
        o = doc.Objects.FindId(oid)
        # find the ids again after the rebuild: by position
        tgt = [pts[i] for i in dang]
        for v in o.Geometry.Vertices:
            for q in tgt:
                if v.ControlNetPoint.DistanceTo(q) < 1e-6:
                    o.SelectSubObject(G.ComponentIndex(G.ComponentIndexType.SubdVertex, int(v.Id)), True, True, True)
        doc.Views.Redraw()
    return ok

# ---------------------------------------------------------------- command
def main():
    doc = sc.doc
    go = RIC.GetObject()
    go.SetCommandPrompt("SubD to clean up and make symmetric again")
    go.GeometryFilter = Rhino.DocObjects.ObjectType.SubD
    go.EnablePreSelect(True, True)
    go.Get()
    if go.CommandResult() != Rhino.Commands.Result.Success: return
    obj = go.Object(0).Object()
    p = dict(sc.sticky.get("SymFix_last", {}))
    for k, v in {"mode": "ReflectRadiate", "n": 4, "a0": 0.0, "tol": 0.5, "centre": "Part"}.items():
        p.setdefault(k, v)
    p.pop("center", None)
    if p["centre"] not in CENTRES: p["centre"] = "Part"
    while True:
        g = RIC.GetOption()
        g.SetCommandPrompt("SymFix  -  Enter to run")
        g.AcceptNothing(True)
        i_m = g.AddOptionList("Mode", System.Array[str](MODES), MODES.index(p["mode"]))
        oi = RIC.OptionInteger(p["n"], 2, 64); g.AddOptionInteger("Segments", oi)
        oa = RIC.OptionDouble(p["a0"]); g.AddOptionDouble("StartAngle", oa)
        ot = RIC.OptionDouble(p["tol"], 0.0, 1000.0); g.AddOptionDouble("Tolerance", ot)
        i_c = g.AddOptionList("Center", System.Array[str](CENTRES), CENTRES.index(p["centre"]))
        r = g.Get()
        p["n"] = oi.CurrentValue; p["a0"] = oa.CurrentValue; p["tol"] = ot.CurrentValue
        if r == Rhino.Input.GetResult.Option:
            if g.OptionIndex() == i_m: p["mode"] = MODES[g.Option().CurrentListOptionIndex]
            if g.OptionIndex() == i_c: p["centre"] = CENTRES[g.Option().CurrentListOptionIndex]
            continue
        if r == Rhino.Input.GetResult.Nothing: break
        return
    picked = None
    if p["centre"] == "Point":
        gp = RIC.GetPoint()
        gp.SetCommandPrompt("Symmetry center (the symmetry planes go through this point)")
        if gp.Get() != Rhino.Input.GetResult.Point: return
        picked = gp.Point()
    sc.sticky["SymFix_last"] = p
    doc.Objects.UnselectAll()
    process(doc, obj, p, picked)

if __name__ == "__main__":
    main()

#! python 3
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# SymLive.py - "Precise" radial + reflect symmetry for SubD (alternative to Reflect/Radiate)
# No snapping by distance: only the (stored) seam vertices are held on their planes.
# Part of rhino-subd-tools (MIT License). Suggested alias: sym
#
#  sym  on a full SubD  -> creates the part to edit (1/2N) on layer "Sym_edit",
#                          the full SubD is locked and updates by itself.
#  sym  on the part     -> Bake (freezes the result, deletes the part) / Refresh / Stop
import Rhino, System, json, math
import Rhino.Geometry as G
import Rhino.Input.Custom as RIC
import scriptcontext as sc

KEY = "SymLive"
RKEY = "SymLiveResult"
HVER = 3

# ------------------------------------------------------------ geometry
def subd_data(sd):
    ids = []; pts = []; idx = {}
    for v in sd.Vertices:
        idx[v.Id] = len(pts); ids.append(v.Id); pts.append(G.Point3d(v.ControlNetPoint))
    faces = [[idx[f.VertexAt(i).Id] for i in range(f.VertexCount)] for f in sd.Faces]
    creases = []; naked = set()
    for e in sd.Edges:
        a, b = idx[e.VertexFrom.Id], idx[e.VertexTo.Id]
        if e.FaceCount == 1: naked.add(a); naked.add(b)
        elif e.Tag == G.SubDEdgeTag.Crease: creases.append((a, b))
    return ids, pts, faces, creases, naked

def make_subd(pts, faces, creases):
    m = G.Mesh()
    for p in pts: m.Vertices.Add(p)
    for f in faces:
        if len(f) == 3: m.Faces.AddFace(f[0], f[1], f[2])
        elif len(f) == 4: m.Faces.AddFace(f[0], f[1], f[2], f[3])
        else:
            fi = [m.Faces.AddFace(f[0], f[k], f[k+1]) for k in range(1, len(f)-1)]
            m.Ngons.AddNgon(G.MeshNgon.Create(System.Collections.Generic.List[int](f), System.Collections.Generic.List[int](fi)))
    m.Normals.ComputeNormals()
    te = m.TopologyEdges; tv = m.TopologyVertices; eids = []
    for a, b in creases:
        e = te.GetEdgeIndex(tv.TopologyVertexIndex(a), tv.TopologyVertexIndex(b))
        if e >= 0: eids.append(e)
    if eids: m.UnweldEdge(System.Collections.Generic.List[int](eids), True)
    return G.SubD.CreateFromMesh(m, G.SubDCreationOptions.InteriorCreases)

class Frame(object):
    def __init__(self, p):
        self.c = G.Point3d(p["cx"], p["cy"], 0.0)
        self.n = int(p["n"]); self.refl = bool(p["refl"]); self.t0 = math.radians(p["a0"])
        self.span = (math.pi / self.n) if self.refl else (2 * math.pi / self.n)
    def ang(self, pt):
        a = math.atan2(pt.Y - self.c.Y, pt.X - self.c.X) - self.t0
        return a % (2 * math.pi)
    def plane_normal(self, which):   # 0 = plane A (angle a0), 1 = plane B (a0+span)
        t = self.t0 + (0 if which == 0 else self.span)
        return G.Vector3d(-math.sin(t), math.cos(t), 0)
    def dist(self, pt, which):
        v = pt - self.c; return abs(v * self.plane_normal(which))
    def raxis(self, pt): return math.hypot(pt.X - self.c.X, pt.Y - self.c.Y)
    def project(self, pt, which):
        if which == 2: return G.Point3d(self.c.X, self.c.Y, pt.Z)
        nrm = self.plane_normal(which); v = pt - self.c
        return pt - nrm * (v * nrm)
    def mirrorA(self):
        return G.Transform.Mirror(G.Plane(self.c, self.plane_normal(0)))
    def rot(self, k):
        return G.Transform.Rotation(2 * math.pi * k / self.n, G.Vector3d.ZAxis, self.c)

def classify(fr, pt, tol):
    if fr.raxis(pt) <= tol: return 2
    dA = fr.dist(pt, 0); dB = fr.dist(pt, 1)
    return 0 if dA <= dB else 1

def rebuild(wedge, p):
    """Builds the full SubD from the part. Returns a SubD."""
    fr = Frame(p)
    ids, pts, faces, creases, naked = subd_data(wedge)
    seam = p.get("seam", {})
    tag = {}
    for i in naked:
        s = seam.get(str(ids[i]))
        tag[i] = s if s is not None else classify(fr, pts[i], p["tol"])
    for i, s in tag.items():
        pts[i] = fr.project(pts[i], s)
    copies = []
    if fr.refl:
        base = [(G.Transform.Identity, False), (fr.mirrorA(), True)]
    else:
        base = [(G.Transform.Identity, False)]
    for k in range(fr.n):
        R = fr.rot(k)
        for T, flip in base:
            copies.append((R * T, flip))
    allp = []; allf = []; allc = []; isnaked = []
    for T, flip in copies:
        off = len(allp)
        for i, q in enumerate(pts):
            q2 = G.Point3d(q); q2.Transform(T); allp.append(q2); isnaked.append(i in tag)
        for f in faces:
            ff = [off + v for v in f]
            if flip: ff = ff[::-1]
            allf.append(ff)
        for a, b in creases: allc.append((off + a, off + b))
    # exact seam welding (seam vertices only, tolerance 1e-4)
    rep = list(range(len(allp))); grid = {}
    q = 1e-4
    for i, pt in enumerate(allp):
        if not isnaked[i]: continue
        key = (round(pt.X / q), round(pt.Y / q), round(pt.Z / q))
        found = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    j = grid.get((key[0]+dx, key[1]+dy, key[2]+dz))
                    if j is not None and allp[j].DistanceTo(pt) < 1e-3: found = j
        if found is None: grid[key] = i
        else: rep[i] = found
    keep = sorted(set(rep)); ni = {o: k for k, o in enumerate(keep)}
    P = [allp[o] for o in keep]
    F = []
    for f in allf:
        nf = [ni[rep[v]] for v in f]
        if len(set(nf)) == len(nf): F.append(nf)
    C = [(ni[rep[a]], ni[rep[b]]) for a, b in allc if ni[rep[a]] != ni[rep[b]]]
    return make_subd(P, F, C)

# ------------------------------------------------------------ live update
def _params(obj):
    s = obj.Attributes.GetUserString(KEY)
    return json.loads(s) if s else None

def update_from_wedge(doc, wobj):
    p = _params(wobj)
    if not p: return False
    rid = System.Guid(p["result"])
    robj = doc.Objects.FindId(rid)
    if robj is None: return False
    sd = rebuild(wobj.Geometry, p)
    if sd is None or not sd.IsValid: return False
    was_locked = robj.IsLocked
    if was_locked: doc.Objects.Unlock(rid, True)
    ok = doc.Objects.Replace(rid, sd)
    if was_locked: doc.Objects.Lock(rid, True)
    return ok

def ensure_handlers():
    st = sc.sticky
    old = st.get("SymLive_handlers")
    if old and len(old) == 4 and old[3] == HVER: return
    if old:
        try:
            Rhino.RhinoDoc.ReplaceRhinoObject -= old[0]; Rhino.RhinoDoc.AddRhinoObject -= old[1]; Rhino.RhinoApp.Idle -= old[2]
        except Exception: pass
    pending = set()
    def on_replace(sender, e):
        try:
            o = e.OldRhinoObject
            if o is not None and o.Attributes.GetUserString(KEY):
                pending.add((e.Document.RuntimeSerialNumber, e.ObjectId))
        except Exception:
            pass
    def on_add(sender, e):   # undo/redo of an edit goes through Add
        try:
            o = e.TheObject
            if o is not None and o.Attributes.GetUserString(KEY):
                pending.add((e.TheObject.Document.RuntimeSerialNumber, o.Id))
        except Exception:
            pass
    def on_idle(sender, e):
        if not pending: return
        if Rhino.Commands.Command.InCommand(): return
        items = list(pending); pending.clear()
        for dsn, oid in items:
            d = Rhino.RhinoDoc.FromRuntimeSerialNumber(dsn)
            if d is None: continue
            o = d.Objects.FindId(oid)
            if o is None or o.IsDeleted: continue
            try:
                update_from_wedge(d, o)
            except Exception as ex:
                print("SymLive: update error: %s" % ex)
            d.Views.Redraw()
    Rhino.RhinoDoc.ReplaceRhinoObject += on_replace
    Rhino.RhinoDoc.AddRhinoObject += on_add
    Rhino.RhinoApp.Idle += on_idle
    st["SymLive_handlers"] = (on_replace, on_add, on_idle, HVER)

# ------------------------------------------------------------ setup
def setup(doc, obj):
    sd = obj.Geometry
    bb = sd.GetBoundingBox(True)
    p = sc.sticky.get("SymLive_last", {"n": 4, "refl": True, "a0": 0.0, "tol": 0.05})
    p = dict(p); p["cx"] = (bb.Min.X + bb.Max.X) / 2.0; p["cy"] = (bb.Min.Y + bb.Max.Y) / 2.0
    while True:
        gp = RIC.GetPoint()
        mode = ("%d x reflect = 1/%d" % (p["n"], 2 * p["n"])) if p["refl"] else ("%d segments = 1/%d" % (p["n"], p["n"]))
        gp.SetCommandPrompt("Symmetry center (Enter = object center)  [%s, angle %g, tol %g]" % (mode, p["a0"], p["tol"]))
        gp.AcceptNothing(True)
        oi_n = RIC.OptionInteger(p["n"], 2, 64); i_n = gp.AddOptionInteger("Segments", oi_n)
        ot_r = RIC.OptionToggle(p["refl"], "No", "Yes"); i_r = gp.AddOptionToggle("Reflect", ot_r)
        od_a = RIC.OptionDouble(p["a0"]); i_a = gp.AddOptionDouble("StartAngle", od_a)
        od_t = RIC.OptionDouble(p["tol"], 0.0, 100.0); i_t = gp.AddOptionDouble("SeamTolerance", od_t)
        r = gp.Get()
        p["n"] = oi_n.CurrentValue; p["refl"] = ot_r.CurrentValue; p["a0"] = od_a.CurrentValue; p["tol"] = od_t.CurrentValue
        if r == Rhino.Input.GetResult.Option: continue
        if r == Rhino.Input.GetResult.Point:
            pt = gp.Point(); p["cx"] = pt.X; p["cy"] = pt.Y; break
        if r == Rhino.Input.GetResult.Nothing: break
        return
    sc.sticky["SymLive_last"] = {"n": p["n"], "refl": p["refl"], "a0": p["a0"], "tol": p["tol"]}
    fr = Frame(p)
    ids, pts, faces, creases, naked = subd_data(sd)
    eps = 1e-7
    keepf = []
    for f in faces:
        c = G.Point3d(0, 0, 0)
        for v in f: c += pts[v]
        c /= len(f)
        if fr.raxis(c) < 1e-9: continue
        a = fr.ang(c)
        if eps < a < fr.span - eps: keepf.append(f)
    if not keepf:
        print("SymLive: no face in the sector."); return
    used = sorted(set(v for f in keepf for v in f)); ni = {o: k for k, o in enumerate(used)}
    wp = [pts[o] for o in used]
    wf = [[ni[v] for v in f] for f in keepf]
    wc = [(ni[a], ni[b]) for a, b in creases if a in ni and b in ni]
    # checks that the cut follows edges: part boundary = on the planes
    wsd = make_subd(wp, wf, wc)
    wids, wpts, _, _, wnaked = subd_data(wsd)
    bad = []; seam = {}
    for i in wnaked:
        s = classify(fr, wpts[i], p["tol"])
        d = 0.0 if s == 2 else fr.dist(wpts[i], s)
        if d > p["tol"]: bad.append((i, d))
        seam[str(wids[i])] = s
    if bad:
        print("SymLive: %d boundary vertices are not on a symmetry plane (max %.3f mm)." % (len(bad), max(d for _, d in bad)))
        print("          -> edges must lie on the planes (check Segments / StartAngle / Center), or increase SeamTolerance.")
        return
    # projects the seam vertices exactly
    for v in wsd.Vertices:
        s = seam.get(str(v.Id))
        if s is not None: v.ControlNetPoint = fr.project(G.Point3d(v.ControlNetPoint), s)
    wsd.ClearEvaluationCache(); wsd.UpdateAllTagsAndSectorCoefficients()
    # layer
    li = doc.Layers.FindByFullPath("Sym_edit", -1)
    if li < 0:
        L = Rhino.DocObjects.Layer(); L.Name = "Sym_edit"; L.Color = System.Drawing.Color.FromArgb(255, 140, 0); li = doc.Layers.Add(L)
    att = obj.Attributes.Duplicate(); att.LayerIndex = li
    att.Name = (obj.Attributes.Name or "SubD") + " [sym part]"
    wid = doc.Objects.AddSubD(wsd, att)
    wobj = doc.Objects.FindId(wid)
    # real ids after adding
    seam2 = {}
    for v in wobj.Geometry.Vertices:
        pt = v.ControlNetPoint
        for vv in wsd.Vertices:
            if vv.Id == v.Id:
                s = seam.get(str(vv.Id))
                if s is not None: seam2[str(v.Id)] = s
                break
    p["seam"] = seam2; p["result"] = str(obj.Id)
    a2 = wobj.Attributes.Duplicate(); a2.SetUserString(KEY, json.dumps(p)); doc.Objects.ModifyAttributes(wid, a2, True)
    ra = obj.Attributes.Duplicate(); ra.SetUserString(RKEY, str(wid)); ra.Mode = Rhino.DocObjects.ObjectMode.Locked
    doc.Objects.ModifyAttributes(obj.Id, ra, True)
    ensure_handlers()
    update_from_wedge(doc, doc.Objects.FindId(wid))
    doc.Objects.UnselectAll(); doc.Objects.Select(wid); doc.Views.Redraw()
    print("SymLive: edit the orange part (layer Sym_edit), the full SubD follows by itself. Run 'sym' on the part to Bake/Stop.")

def manage(doc, wobj):
    ensure_handlers()
    p = _params(wobj)
    go = RIC.GetOption()
    go.SetCommandPrompt("SymLive")
    i_b = go.AddOption("Bake"); i_r = go.AddOption("Refresh"); i_s = go.AddOption("Stop")
    go.AcceptNothing(True)
    r = go.Get()
    if r == Rhino.Input.GetResult.Cancel: return
    if r == Rhino.Input.GetResult.Nothing: choice = i_r
    else: choice = go.OptionIndex()
    rid = System.Guid(p["result"])
    if choice == i_r or choice == i_b:
        update_from_wedge(doc, wobj)
    if choice in (i_b, i_s):
        robj = doc.Objects.FindId(rid)
        if robj:
            ra = robj.Attributes.Duplicate(); ra.Mode = Rhino.DocObjects.ObjectMode.Normal; ra.DeleteUserString(RKEY)
            doc.Objects.ModifyAttributes(rid, ra, True)
        if choice == i_b:
            doc.Objects.Delete(wobj.Id, True)
            doc.Objects.UnselectAll(); doc.Objects.Select(rid)
            print("SymLive: Bake done, full SubD released.")
        else:
            a = wobj.Attributes.Duplicate(); a.DeleteUserString(KEY); doc.Objects.ModifyAttributes(wobj.Id, a, True)
            print("SymLive: link removed (the part and the full SubD remain).")
    doc.Views.Redraw()

def main():
    doc = sc.doc
    go = RIC.GetObject()
    go.SetCommandPrompt("Select a full SubD (or the orange part already in symmetry)")
    go.GeometryFilter = Rhino.DocObjects.ObjectType.SubD
    go.EnablePreSelect(True, True)
    go.Get()
    if go.CommandResult() != Rhino.Commands.Result.Success: return
    obj = go.Object(0).Object()
    if obj.Attributes.GetUserString(KEY):
        manage(doc, obj); return
    w = obj.Attributes.GetUserString(RKEY)
    if w:
        wo = doc.Objects.FindId(System.Guid(w))
        if wo: manage(doc, wo); return
    setup(doc, obj)

if __name__ == "__main__":
    main()

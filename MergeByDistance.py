#! python 3
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# MergeByDistance.py  -  Blender-style "Merge by Distance" for Mesh and SubD (Rhino 8/9)
# Part of rhino-subd-tools (MIT License)
# Usage: select one or more Mesh / SubD objects (or run first, then select),
#        adjust the distance -> the vertices that will merge are highlighted live,
#        Enter to apply, Esc to cancel. Undo (Ctrl+Z) works.
import Rhino
import Rhino.Geometry as G
import Rhino.Input.Custom as RIC
import scriptcontext as sc
import System

STICKY_KEY = "MergeByDistance_tol"

# ---------------------------------------------------------------- clustering
def clusters_from_points(pts, tol):
    """Union-find: groups points closer than tol (transitive, like Blender)."""
    n = len(pts)
    parent = list(range(n))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    if tol > 0 and n > 1:
        tree = G.RTree()
        for i, p in enumerate(pts):
            tree.Insert(p, i)
        for i, p in enumerate(pts):
            hits = []
            def cb(sender, e):
                hits.append(e.Id)
            tree.Search(G.Sphere(p, tol), cb)
            for j in hits:
                if j != i and pts[i].DistanceTo(pts[j]) <= tol:
                    ri, rj = find(i), find(j)
                    if ri != rj:
                        parent[rj] = ri
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return [g for g in groups.values()]

# ---------------------------------------------------------------- per-object data
class Item(object):
    def __init__(self, rhobj):
        self.obj = rhobj
        self.geo = rhobj.Geometry
        self.is_subd = isinstance(self.geo, G.SubD)
        self.pts = []; self.faces = []; self.creases = []; self.ids = []
        if self.is_subd:
            idx = {}
            for v in self.geo.Vertices:
                idx[v.Id] = len(self.pts); self.pts.append(G.Point3d(v.ControlNetPoint)); self.ids.append(v.Id)
            for f in self.geo.Faces:
                self.faces.append([idx[f.VertexAt(i).Id] for i in range(f.VertexCount)])
            for e in self.geo.Edges:
                if e.Tag == G.SubDEdgeTag.Crease and e.FaceCount == 2:
                    self.creases.append((idx[e.VertexFrom.Id], idx[e.VertexTo.Id]))
        else:
            m = self.geo
            for i in range(m.Vertices.Count):
                self.pts.append(G.Point3d(m.Vertices[i])); self.ids.append(i)
            for f in m.Faces:
                self.faces.append([f.A, f.B, f.C, f.D] if f.IsQuad else [f.A, f.B, f.C])
        self.groups = []

    def compute(self, tol):
        self.groups = [g for g in clusters_from_points(self.pts, tol) if len(g) > 1]
        return sum(len(g) - 1 for g in self.groups)

    def highlight(self):
        self.obj.Select(False)
        ct = Rhino.Geometry.ComponentIndexType.SubdVertex if self.is_subd else Rhino.Geometry.ComponentIndexType.MeshVertex
        for g in self.groups:
            for i in g:
                self.obj.SelectSubObject(G.ComponentIndex(ct, int(self.ids[i])), True, True, True)

    def build(self, mode_center, keep_creases=False):
        n = len(self.pts)
        rep = list(range(n))
        for g in self.groups:
            for i in g: rep[i] = g[0]
        newpos = {}
        for g in self.groups:
            if mode_center:
                c = G.Point3d(0, 0, 0)
                for i in g: c += self.pts[i]
                newpos[g[0]] = c / len(g)
            else:
                newpos[g[0]] = self.pts[g[0]]
        keep = sorted(set(rep)); newidx = {o: k for k, o in enumerate(keep)}
        mesh = G.Mesh()
        for o in keep:
            mesh.Vertices.Add(newpos.get(o, self.pts[o]))
        removed = 0
        for f in self.faces:
            nf = []
            for v in f:
                nv = newidx[rep[v]]
                if not nf or nf[-1] != nv: nf.append(nv)
            if len(nf) > 1 and nf[0] == nf[-1]: nf.pop()
            if len(set(nf)) != len(nf) or len(nf) < 3:
                removed += 1; continue
            if len(nf) == 3: mesh.Faces.AddFace(nf[0], nf[1], nf[2])
            elif len(nf) == 4: mesh.Faces.AddFace(nf[0], nf[1], nf[2], nf[3])
            else:
                fi = []
                for k in range(1, len(nf) - 1):
                    fi.append(mesh.Faces.AddFace(nf[0], nf[k], nf[k + 1]))
                mesh.Ngons.AddNgon(G.MeshNgon.Create(System.Collections.Generic.List[int](nf), System.Collections.Generic.List[int](fi)))
        mesh.Normals.ComputeNormals(); mesh.Compact()
        if not self.is_subd:
            return mesh, removed
        # SubD: rebuilt while keeping the creases
        te = mesh.TopologyEdges; tv = mesh.TopologyVertices
        eids = []
        for a, b in (self.creases if keep_creases else []):
            na, nb = newidx[rep[a]], newidx[rep[b]]
            if na == nb: continue
            e = te.GetEdgeIndex(tv.TopologyVertexIndex(na), tv.TopologyVertexIndex(nb))
            if e >= 0: eids.append(e)
        if eids:
            mesh.UnweldEdge(System.Collections.Generic.List[int](eids), True)
        sd = G.SubD.CreateFromMesh(mesh, G.SubDCreationOptions.InteriorCreases)
        return sd, removed

# ---------------------------------------------------------------- command
def main():
    doc = sc.doc
    go = RIC.GetObject()
    go.SetCommandPrompt("Select the Mesh / SubD objects to merge")
    go.GeometryFilter = Rhino.DocObjects.ObjectType.Mesh | Rhino.DocObjects.ObjectType.SubD
    go.SubObjectSelect = False
    go.GroupSelect = True
    go.GetMultiple(1, 0)
    if go.CommandResult() != Rhino.Commands.Result.Success: return
    items = [Item(go.Object(i).Object()) for i in range(go.ObjectCount)]

    tol = sc.sticky.get(STICKY_KEY, max(doc.ModelAbsoluteTolerance * 10, 0.01))
    mode_center = True
    keep_creases = sc.sticky.get(STICKY_KEY + "_plis", False)
    while True:
        merged = sum(it.compute(tol) for it in items)
        doc.Objects.UnselectAll()
        for it in items: it.highlight()
        doc.Views.Redraw()
        gn = RIC.GetNumber()
        gn.SetCommandPrompt("Distance = %g mm  ->  %d vertices will merge. Type a distance, or Enter to APPLY" % (tol, merged))
        gn.SetLowerLimit(0.0, False)
        gn.AcceptNothing(True)
        o_x2 = gn.AddOption("Plus_x2"); o_d2 = gn.AddOption("Minus_div2")
        o_auto = gn.AddOption("AutoDuplicates")
        o_mode = gn.AddOption("Position", "Center" if mode_center else "First")
        o_plis = gn.AddOption("SubDCreases", "Keep" if keep_creases else "AllSmooth")
        r = gn.Get()
        if r == Rhino.Input.GetResult.Number:
            tol = gn.Number(); continue
        if r == Rhino.Input.GetResult.Option:
            oi = gn.OptionIndex()
            if oi == o_x2: tol *= 2.0
            elif oi == o_d2: tol /= 2.0
            elif oi == o_auto: tol = doc.ModelAbsoluteTolerance
            elif oi == o_mode: mode_center = not mode_center
            elif oi == o_plis: keep_creases = not keep_creases
            continue
        if r == Rhino.Input.GetResult.Cancel:
            doc.Objects.UnselectAll(); doc.Views.Redraw(); return  # Esc
        break  # Enter / right click = apply
    sc.sticky[STICKY_KEY] = tol
    sc.sticky[STICKY_KEY + "_plis"] = keep_creases
    doc.Objects.UnselectAll()
    tot_v = 0; tot_f = 0
    for it in items:
        if not it.groups: continue
        newgeo, removed = it.build(mode_center, keep_creases)
        if newgeo is None or not newgeo.IsValid:
            print("Object %s: invalid result, skipped." % it.obj.Id); continue
        if it.is_subd: doc.Objects.Replace(it.obj.Id, newgeo)
        else: doc.Objects.Replace(it.obj.Id, newgeo)
        doc.Objects.Select(it.obj.Id)
        tot_v += sum(len(g) - 1 for g in it.groups); tot_f += removed
    doc.Views.Redraw()
    print("MergeByDistance: %d vertices merged, %d degenerate faces removed (distance = %s)" % (tot_v, tot_f, tol))

if __name__ == "__main__":
    main()

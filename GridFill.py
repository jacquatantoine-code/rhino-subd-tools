#! python3
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# GridFill.py  -  Blender-style Grid Fill for Rhino 9 SubD (suggested alias: gf)
#
# Usage: select the boundary edges of the hole (several holes allowed), then run gf.
#        The hole is filled right away. Without a selection: click an edge of the hole.
# Settings afterwards (single hole), like Blender's panel:
#   Span      number of edges on one side of the grid (other side = n/2 - Span)
#   Offset    rotates the grid corners along the boundary
#   Smooth    relaxation passes on inner vertices (0 = same as Blender)
#   Auto      recomputes Span and Offset from the boundary angles
# Enter or Esc to finish, Undo to go back.
#
# The boundary must have an even number of edges (same rule as Blender).
# Interpolation: based on bm_grid_fill_array (bmo_fill_grid.cc, Blender),
# each grid row follows the shape of the opposite sides, carried
# between the rail points (transform_point_by_seg_v3), then blended.

import math
import System
import Rhino
import Rhino.Geometry as G
import Rhino.Input.Custom as RIC
from Rhino.DocObjects import ObjectType
from Rhino.Geometry import ComponentIndexType

try:
    doc = __rhino_doc__
except NameError:
    import scriptcontext
    doc = scriptcontext.doc


# ---------------------------------------------------------------- hole boundary

def naked_edges_of(v, exclude_id):
    out = []
    for i in range(v.EdgeCount):
        e = v.EdgeAt(i)
        if e is not None and e.FaceCount == 1 and e.Id != exclude_id:
            out.append(e)
    return out


def boundary_loop(subd, edge):
    """Returns the vertices of the closed boundary containing 'edge', oriented
    so the new faces get the same normal as the neighbouring faces."""
    if edge.FaceCount != 1:
        return None
    v_start = edge.VertexFrom
    verts = [v_start, edge.VertexTo]
    prev = edge
    guard = subd.Edges.Count + 2
    while guard > 0:
        guard -= 1
        v = verts[-1]
        cand = naked_edges_of(v, prev.Id)
        if not cand:
            return None
        e = cand[0]
        if len(cand) > 1:
            # non-manifold vertex: keep the edge closing back to the start if possible
            for c in cand:
                if c.VertexFrom.Id == v_start.Id or c.VertexTo.Id == v_start.Id:
                    e = c
                    break
        nxt = e.VertexTo if e.VertexFrom.Id == v.Id else e.VertexFrom
        if nxt.Id == v_start.Id:
            break
        verts.append(nxt)
        prev = e
    else:
        return None

    # orientation: the existing face runs along the edge in one direction,
    # the new face must run along it in the other.
    f = edge.FaceAt(0)
    match = True
    for k in range(f.EdgeCount):
        if f.EdgeAt(k).Id == edge.Id:
            match = f.EdgeDirectionMatchesFaceOrientation(k)
            break
    if match:
        verts = [verts[0]] + verts[:0:-1]
    return verts


def all_holes(subd):
    seen = set()
    loops = []
    for e in subd.Edges:
        if e.FaceCount == 1 and e.Id not in seen:
            loop = boundary_loop(subd, e)
            if loop:
                n = len(loop)
                for i in range(n):
                    ee = subd.Edges.FindOrAdd(loop[i], loop[(i + 1) % n])
                    seen.add(ee.Id)
                loops.append(loop)
            seen.add(e.Id)
    return loops


# ---------------------------------------------------------------- grid

def corner_indices(n, span, offset):
    a = span
    b = n // 2 - span
    return [(offset) % n, (offset + a) % n, (offset + a + b) % n, (offset + 2 * a + b) % n]


def turning_angle(pts, i, k=1):
    n = len(pts)
    d0 = pts[i] - pts[(i - k) % n]
    d1 = pts[(i + k) % n] - pts[i]
    if d0.IsTiny() or d1.IsTiny():
        return 0.0
    return G.Vector3d.VectorAngle(d0, d1)


def loop_normal(pts):
    """Average normal of the boundary (Newell's method)."""
    N = G.Vector3d(0, 0, 0)
    n = len(pts)
    for i in range(n):
        p, q = pts[i], pts[(i + 1) % n]
        N += G.Vector3d((p.Y - q.Y) * (p.Z + q.Z), (p.Z - q.Z) * (p.X + q.X), (p.X - q.X) * (p.Y + q.Y))
    N.Unitize()
    return N


def grid_quality(pts, span, offset, N):
    """Number of flipped or collapsed quads, and the worst alignment with N."""
    a, b, P, _ = build_grid(pts, span, offset)
    bad = 0
    worst = 1.0
    for y in range(b):
        for x in range(a):
            c = G.Vector3d.CrossProduct(P[y + 1][x + 1] - P[y][x], P[y + 1][x] - P[y][x + 1])
            L = c.Length
            if L < 1e-12:
                bad += 1
                worst = min(worst, -1.0)
                continue
            dot = (c * N) / L
            if dot < 0.2:
                bad += 1
            worst = min(worst, dot)
    return bad, worst


def auto_span_offset(pts, accept=None):
    """Automatic corner choice.
    1. preselection by angle (sharp corners, fairly balanced grid)
    2. build the candidate grids and keep the one without flipped quads,
       with the sharpest corners, then the most regular one."""
    n = len(pts)
    k = max(1, n // 16)
    ang = [turning_angle(pts, i, k) for i in range(n)]
    N = loop_normal(pts)
    cands = []
    for span in range(1, n // 2):
        for off in range(n // 2):          # off and off + n/2 give the same grid
            c = corner_indices(n, span, off)
            score = sum(ang[i] for i in c) - 0.15 * abs(span - n / 4.0)
            cands.append((score, span, off))
    cands.sort(key=lambda t: -t[0])
    # the best ones by angle + all those close to a square grid
    q = n / 4.0
    pool = cands[:12] + [c for c in cands if abs(c[1] - q) <= 1.5]
    seen = set()
    best = None
    if accept is not None:
        ok = [c for c in cands if accept(c[1], c[2])]
        if ok:
            pool = ok[:12] + [c for c in ok if abs(c[1] - q) <= 1.5]
    for score, span, off in pool:
        if (span, off) in seen:
            continue
        seen.add((span, off))
        bad, worst = grid_quality(pts, span, off, N)
        key = (-bad, round(score, 3), worst)
        if best is None or key > best[0]:
            best = (key, span, off)
    return best[1], best[2]


def seg_map(p, s0, s1, d0, d1):
    """transform_point_by_seg_v3: carries p from segment s0-s1 to d0-d1
    (minimal rotation + uniform scale)."""
    vs = s1 - s0
    vd = d1 - d0
    ls = vs.Length
    ld = vd.Length
    if ls < 1e-12 or ld < 1e-12:
        return d0 + (p - s0)
    vec = p - s0
    if not vs.IsParallelTo(vd, 1e-9) == 1:
        rot = G.Transform.Rotation(vs, vd, G.Point3d.Origin)
        vec.Transform(rot)
    vec *= ld / ls
    return d0 + vec


def build_grid(pts, span, offset, relax=0):
    """pts: boundary points (n even). Returns (a, b, P) where P[y][x] is a Point3d
    and the boundary indices in the loop (-1 for inner vertices)."""
    n = len(pts)
    a = span
    b = n // 2 - span
    P = [[None] * (a + 1) for _ in range(b + 1)]
    I = [[-1] * (a + 1) for _ in range(b + 1)]

    def setb(x, y, k):
        k %= n
        P[y][x] = G.Point3d(pts[k])
        I[y][x] = k

    o = offset
    for x in range(a + 1):            # bottom, y = 0
        setb(x, 0, o + x)
    for y in range(b + 1):            # right, x = a
        setb(a, y, o + a + y)
    for i in range(a + 1):            # top, y = b, x decreasing
        setb(a - i, b, o + a + b + i)
    for j in range(b + 1):            # left, x = 0, y decreasing
        setb(0, b - j, o + 2 * a + b + j)

    for y in range(1, b):
        for x in range(1, a):
            # rows: bottom and top shapes carried between the left/right rails
            ra = seg_map(P[0][x], P[0][0], P[0][a], P[y][0], P[y][a])
            rb = seg_map(P[b][x], P[b][0], P[b][a], P[y][0], P[y][a])
            t = float(y) / b
            row = G.Point3d(ra.X + (rb.X - ra.X) * t, ra.Y + (rb.Y - ra.Y) * t, ra.Z + (rb.Z - ra.Z) * t)
            # columns: left and right shapes carried between bottom/top
            ca = seg_map(P[y][0], P[0][0], P[b][0], P[0][x], P[b][x])
            cb = seg_map(P[y][a], P[0][a], P[b][a], P[0][x], P[b][x])
            s = float(x) / a
            col = G.Point3d(ca.X + (cb.X - ca.X) * s, ca.Y + (cb.Y - ca.Y) * s, ca.Z + (cb.Z - ca.Z) * s)
            P[y][x] = G.Point3d((row.X + col.X) * 0.5, (row.Y + col.Y) * 0.5, (row.Z + col.Z) * 0.5)

    for _ in range(relax):
        Q = [[G.Point3d(p) for p in r] for r in P]
        for y in range(1, b):
            for x in range(1, a):
                avg = (P[y - 1][x] + P[y + 1][x] + P[y][x - 1] + P[y][x + 1]) / 4.0
                Q[y][x] = G.Point3d(P[y][x] * 0.5 + avg * 0.5)
        P = Q
    return a, b, P, I


# ---------------------------------------------------------------- SubD

def fill_subd(subd, loop, span, offset, relax):
    """Adds the grid to 'subd' (modified in place). 'loop' = vertices of this SubD."""
    pts = [v.ControlNetPoint for v in loop]
    a, b, P, I = build_grid(pts, span, offset, relax)

    V = [[None] * (a + 1) for _ in range(b + 1)]
    for y in range(b + 1):
        for x in range(a + 1):
            if I[y][x] >= 0:
                V[y][x] = loop[I[y][x]]
            else:
                V[y][x] = subd.Vertices.Add(G.SubDVertexTag.Smooth, P[y][x])

    n = len(loop)
    old_edges = [subd.Edges.FindOrAdd(loop[i], loop[(i + 1) % n]) for i in range(n)]

    for y in range(b):
        for x in range(a):
            v00, v10, v11, v01 = V[y][x], V[y][x + 1], V[y + 1][x + 1], V[y + 1][x]
            es = [subd.Edges.FindOrAdd(v00, v10),
                  subd.Edges.FindOrAdd(v10, v11),
                  subd.Edges.FindOrAdd(v11, v01),
                  subd.Edges.FindOrAdd(v01, v00)]
            for e in es:
                if e.Tag == G.SubDEdgeTag.Unset:
                    e.Tag = G.SubDEdgeTag.Smooth
            f = subd.Faces.Add(es)
            if f is None:
                raise Exception("Face creation refused at (%d, %d)" % (x, y))

    # the old boundary becomes interior: smooth edges, smooth vertices
    # unless they are still on another boundary or on a crease
    for e in old_edges:
        if e.Tag == G.SubDEdgeTag.Crease and e.FaceCount == 2 and not e.IsSharp:
            e.Tag = G.SubDEdgeTag.Smooth
    for v in loop:
        still_crease = False
        for i in range(v.EdgeCount):
            e = v.EdgeAt(i)
            if e.FaceCount != 2 or e.Tag == G.SubDEdgeTag.Crease:
                still_crease = True
                break
        if not still_crease:
            v.Tag = G.SubDVertexTag.Smooth

    subd.UpdateAllTagsAndSectorCoefficients()
    subd.ClearEvaluationCache()
    return subd


# ---------------------------------------------------------------- preview

class GridPreview(Rhino.Display.DisplayConduit):
    def __init__(self):
        super().__init__()
        self.lines = []
        self.corners = []

    def CalculateBoundingBox(self, e):
        for ln in self.lines:
            e.IncludeBoundingBox(ln.BoundingBox)

    def DrawForeground(self, e):
        col = System.Drawing.Color.FromArgb(255, 140, 0)
        for ln in self.lines:
            e.Display.DrawLine(ln, col, 2)
        for p in self.corners:
            e.Display.DrawPoint(p, Rhino.Display.PointStyle.RoundSimple, 7, System.Drawing.Color.Red)


def preview_lines(pts, span, offset, relax):
    a, b, P, _ = build_grid(pts, span, offset, relax)
    lines = []
    for y in range(b + 1):
        for x in range(a):
            lines.append(G.Line(P[y][x], P[y][x + 1]))
    for x in range(a + 1):
        for y in range(b):
            lines.append(G.Line(P[y][x], P[y + 1][x]))
    corners = [P[0][0], P[0][a], P[b][a], P[b][0]]
    return lines, corners


# ---------------------------------------------------------------- command

class SubDEdgeOrObject(RIC.GetObject):
    def CustomGeometryFilter(self, rhObject, geometry, ci):
        return isinstance(rhObject.Geometry, G.SubD)


def preselected_holes():
    """Holes given by the boundary edges already selected.
    Returns [(Rhino object, [one edge id per hole])]."""
    out = []
    for o in doc.Objects.GetObjectList(ObjectType.SubD):
        cis = o.GetSelectedSubObjects()
        if not cis:
            continue
        subd = o.Geometry
        seeds = []
        covered = set()
        for ci in cis:
            if ci.ComponentIndexType != ComponentIndexType.SubdEdge:
                continue
            e = subd.Edges.Find(System.UInt32(ci.Index))
            if e is None or e.FaceCount != 1 or e.Id in covered:
                continue
            loop = boundary_loop(subd, e)
            if not loop:
                continue
            n = len(loop)
            for i in range(n):
                covered.add(subd.Edges.FindOrAdd(loop[i], loop[(i + 1) % n]).Id)
            seeds.append(e.Id)
        if seeds:
            out.append((o, seeds))
    return out


def picked_hole():
    """No preselection: click an edge of the hole (or a SubD with a single hole)."""
    go = SubDEdgeOrObject()
    go.SetCommandPrompt("Select an edge of the hole boundary (or a SubD with a single hole)")
    go.GeometryFilter = ObjectType.SubD | ObjectType.EdgeFilter
    go.SubObjectSelect = True
    go.EnablePreSelect(False, True)
    go.DeselectAllBeforePostSelect = False
    if go.Get() != Rhino.Input.GetResult.Object:
        return []
    objref = go.Object(0)
    o = objref.Object()
    if o is None or not isinstance(o.Geometry, G.SubD):
        print("A SubD edge is required.")
        return []
    e = objref.SubDEdge()
    if e is not None:
        if e.FaceCount != 1:
            print("This edge is not on an open boundary.")
            return []
        return [(o, [e.Id])]
    holes = all_holes(o.Geometry)
    if len(holes) != 1:
        print("%d holes found: select the edges of the hole to fill." % len(holes))
        return []
    loop = holes[0]
    e = o.Geometry.Edges.FindOrAdd(loop[0], loop[1])
    return [(o, [e.Id])]


def loop_from_seed(subd, seed):
    """seed = midpoint of a boundary edge (stable even if ids change)."""
    best = None
    for e in subd.Edges:
        if e.FaceCount != 1:
            continue
        m = (e.VertexFrom.ControlNetPoint + e.VertexTo.ControlNetPoint) * 0.5
        dd = m.DistanceTo(seed)
        if best is None or dd < best[0]:
            best = (dd, e)
    return boundary_loop(subd, best[1]) if best else None


def edge_mid(subd, edge_id):
    e = subd.Edges.Find(System.UInt32(edge_id))
    return (e.VertexFrom.ControlNetPoint + e.VertexTo.ControlNetPoint) * 0.5


# ---------------------------------------------------------------- symmetry (native Reflect)

def mirror_pt(p, plane):
    d = (p - plane.Origin) * plane.Normal
    return p - plane.Normal * (2.0 * d)


class VertexFinder(object):
    def __init__(self, subd, tol):
        self.tol = tol
        self.cell = max(tol * 4.0, 1e-9)
        self.grid = {}
        for v in subd.Vertices:
            self.grid.setdefault(self.key(v.ControlNetPoint), []).append(v)

    def key(self, p):
        c = self.cell
        return (int(math.floor(p.X / c)), int(math.floor(p.Y / c)), int(math.floor(p.Z / c)))

    def find(self, p):
        kx, ky, kz = self.key(p)
        best = None
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for k in (-1, 0, 1):
                    for v in self.grid.get((kx + i, ky + j, kz + k), ()):
                        dd = v.ControlNetPoint.DistanceTo(p)
                        if dd <= self.tol and (best is None or dd < best[0]):
                            best = (dd, v)
        return best[1] if best else None


def find_mirror_plane(subd):
    """Mirror symmetry plane of the control net (Reflect), among the main planes
    through the origin or through the bounding box center."""
    bb = subd.GetBoundingBox(False)
    tol = max(doc.ModelAbsoluteTolerance, bb.Diagonal.Length * 1e-6)
    finder = VertexFinder(subd, tol)
    verts = list(subd.Vertices)
    tried = []
    for o in (G.Point3d.Origin, bb.Center):
        for nrm in (G.Vector3d.XAxis, G.Vector3d.YAxis, G.Vector3d.ZAxis):
            pl = G.Plane(o, nrm)
            if any(abs((pl.Origin - t.Origin) * nrm) < tol and t.Normal == nrm for t in tried):
                continue
            tried.append(pl)
            if all(finder.find(mirror_pt(v.ControlNetPoint, pl)) is not None for v in verts):
                return pl
    return None


def reflect_native(oid, plane):
    """Puts back a native Reflect symmetry on the given plane (Reflect XAxis macro,
    construction plane set so that X and Z lie in the mirror plane)."""
    n = plane.Normal
    helper = G.Vector3d.ZAxis if abs(n * G.Vector3d.ZAxis) < 0.9 else G.Vector3d.XAxis
    xa = G.Vector3d.CrossProduct(n, helper)
    xa.Unitize()
    vp = doc.Views.ActiveView.ActiveViewport
    old = vp.ConstructionPlane()
    vp.SetConstructionPlane(G.Plane(plane.Origin, xa, n))
    try:
        doc.Objects.UnselectAll()
        doc.Objects.Select(oid)
        ok = Rhino.RhinoApp.RunScript("_Reflect _XAxis _Enter", False)
    finally:
        vp.SetConstructionPlane(old)
        doc.Objects.UnselectAll()
    return ok


def remove_symmetry(oid):
    doc.Objects.UnselectAll()
    doc.Objects.Select(oid)
    ok = Rhino.RhinoApp.RunScript("_RemoveSymmetry", False)
    doc.Objects.UnselectAll()
    return ok


# ---------------------------------------------------------------- filling

def build_result(src, seeds, params, plane=None):
    """New SubD with the holes filled. params[i] = (span, offset, relax) or None (auto).
    With a symmetry plane, the mirrored hole is filled the same way and a hole
    cut by the plane gets a symmetric grid."""
    subd = src.Duplicate()
    finder = None
    if plane is not None:
        bb = subd.GetBoundingBox(False)
        finder = VertexFinder(subd, max(doc.ModelAbsoluteTolerance, bb.Diagonal.Length * 1e-6))
    done = set()
    sizes = []
    for i, seed in enumerate(seeds):
        loop = loop_from_seed(subd, seed)
        if not loop:
            raise Exception("hole boundary not found")
        key = frozenset(v.Id for v in loop)
        if key in done:
            sizes.append(len(loop))
            continue
        n = len(loop)
        if n % 2 == 1:
            raise Exception("the boundary has %d edges (odd): add or remove a vertex on the boundary, as in Blender" % n)
        if n < 4:
            raise Exception("hole too small")

        mirror_loop = None
        accept = None
        if plane is not None:
            partners = [finder.find(mirror_pt(v.ControlNetPoint, plane)) for v in loop]
            if all(p is not None for p in partners):
                pid = [p.Id for p in partners]
                if set(pid) == set(v.Id for v in loop):
                    # hole cut by the plane: m(loop[i]) = loop[(c - i) % n]
                    pos = dict((v.Id, k) for k, v in enumerate(loop))
                    c = pos[pid[0]] % n
                    def accept(sp, off, c=c, n=n):
                        cs = set(corner_indices(n, sp, off))
                        return set((c - k) % n for k in cs) == cs
                else:
                    mirror_loop = [partners[(-k) % n] for k in range(n)]

        if params[i] is None:
            sp, off = auto_span_offset([v.ControlNetPoint for v in loop], accept)
            params[i] = (sp, off, 0)
        sp, off, rel = params[i]
        fill_subd(subd, loop, sp, off, rel)
        done.add(key)
        if mirror_loop is not None:
            mkey = frozenset(v.Id for v in mirror_loop)
            if mkey not in done:
                fill_subd(subd, mirror_loop, sp, (-(off + sp)) % n, rel)
                done.add(mkey)
        sizes.append(n)
    if not subd.IsValid:
        raise Exception("the resulting SubD is not valid")
    return subd, sizes


class Job(object):
    def __init__(self, oid, seeds_ids):
        o = doc.Objects.FindId(oid)
        self.oid = oid
        self.original = o.Geometry.Duplicate()      # for Undo (keeps the symmetry)
        self.seeds = [edge_mid(o.Geometry, i) for i in seeds_ids]
        self.params = [None] * len(self.seeds)
        self.work = self.original
        self.plane = None
        self.sizes = []

    def prepare(self):
        """Direct attempt; if the SubD has native symmetry, it is removed first."""
        try:
            build_result(self.work, self.seeds, list(self.params))
            return True
        except Exception:
            pass
        if not self.original.IsValid:
            raise Exception("the input SubD is not valid")
        plane = find_mirror_plane(self.original)
        if plane is None:
            raise Exception("symmetry not recognized (Radiate?). Run RemoveSymmetry before gf")
        if not remove_symmetry(self.oid):
            raise Exception("RemoveSymmetry failed")
        self.work = doc.Objects.FindId(self.oid).Geometry.Duplicate()
        self.plane = plane
        return True

    def apply(self):
        res, self.sizes = build_result(self.work, self.seeds, self.params, self.plane)
        doc.Objects.Replace(self.oid, res)
        if self.plane is not None:
            n_faces = res.Faces.Count
            reflect_native(self.oid, self.plane)
            g = doc.Objects.FindId(self.oid).Geometry
            if g.Faces.Count != n_faces:
                doc.Objects.Replace(self.oid, res)
                print("Warning: the symmetry could not be restored, the part has no symmetry now.")
                self.plane = None
        doc.Views.Redraw()

    def undo(self):
        doc.Objects.Replace(self.oid, self.original)
        doc.Views.Redraw()


def main():
    found = preselected_holes()
    if not found:
        found = picked_hole()
    if not found:
        return

    jobs = []
    for o, seed_ids in found:
        job = Job(o.Id, seed_ids)
        try:
            job.prepare()
            job.apply()
        except Exception as ex:
            print("Grid Fill failed: %s." % ex)
            if job.work is not job.original:
                job.undo()
            continue
        jobs.append(job)
    doc.Objects.UnselectAll()
    doc.Views.Redraw()
    if not jobs:
        return
    sym = any(j.plane is not None for j in jobs)
    n_holes = sum(len(j.seeds) for j in jobs)
    if n_holes > 1:
        print("Grid Fill: %d holes filled%s." % (n_holes, " (symmetry kept)" if sym else ""))
        return

    # single hole: settings afterwards, like Blender's panel
    job = jobs[0]
    n = job.sizes[0]
    while True:
        span, offset, relax = job.params[0]
        gopt = RIC.GetOption()
        gopt.SetCommandPrompt("Grid Fill done (grid %d x %d%s). Enter to finish"
                              % (span, n // 2 - span, ", symmetry kept" if job.plane is not None else ""))
        gopt.AcceptNothing(True)
        o_span = RIC.OptionInteger(span, 1, n // 2 - 1)
        o_off = RIC.OptionInteger(offset, -1000, 1000)
        o_rel = RIC.OptionInteger(relax, 0, 50)
        gopt.AddOptionInteger("Span", o_span)
        gopt.AddOptionInteger("Offset", o_off)
        i_m = gopt.AddOption("OffsetMinus")
        i_p = gopt.AddOption("OffsetPlus")
        gopt.AddOptionInteger("Smooth", o_rel)
        i_auto = gopt.AddOption("Auto")
        i_undo = gopt.AddOption("Undo")
        res = gopt.Get()
        if res != Rhino.Input.GetResult.Option:
            break      # Enter or Esc: keep the result
        idx = gopt.OptionIndex()
        if idx == i_undo:
            job.undo()
            print("Grid Fill undone.")
            return
        span = o_span.CurrentValue
        offset = o_off.CurrentValue % n
        relax = o_rel.CurrentValue
        if idx == i_auto:
            job.params[0] = None
        else:
            if idx == i_m:
                offset = (offset - 1) % n
            elif idx == i_p:
                offset = (offset + 1) % n
            job.params[0] = (span, offset, relax)
        try:
            job.apply()
        except Exception as ex:
            print("Setting failed: %s." % ex)


if __name__ == "__main__":
    main()

#! python3
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# MiterTube.py - Rhino 8/9 - round tube with miter cuts (suggested alias: mt)
# Select curves (with or without Curve Piping) -> real solid tube,
# mitered at each corner (90 deg -> 45 deg), straight cut ends.
# Asks for the diameter (suggests the Curve Piping one, which is then turned off).
# Running it again on the same curve replaces the previous tube.
# 3D curves: lines + fillets -> sharp corners rebuilt;
# free curves (splines) -> tube following the curve, miter at each sharp corner.

import math
import System
import Rhino
import Rhino.Geometry as G
import rhinoscriptsyntax as rs
import scriptcontext as sc

_pp = [None]


def piping(doc):
    if _pp[0] is None:
        asm = [a for a in System.AppDomain.CurrentDomain.GetAssemblies()
               if a.GetName().Name == "RhinoCommon"][0]
        t = [x for x in asm.GetTypes() if x.Name == "DisplacementDynamicAccess"][0]
        _pp[0] = t.GetMethod("CurvePipingParameters").Invoke(
            System.Activator.CreateInstance(t, True), [System.UInt32(doc.RuntimeSerialNumber)])
    return _pp[0]


def pipe_radius(doc, obj):
    try:
        op = piping(doc).GetCurvePipingObjectParameters(obj)
        if op is not None and op.On:
            return op.Radius
    except Exception:
        pass
    r = obj.Attributes.GetUserString("miter_radius")
    return float(r) if r else None


def pipe_off(doc, obj):
    keep = [o.Id for o in doc.Objects.GetSelectedObjects(False, False)]
    doc.Objects.UnselectAll()
    doc.Objects.Select(obj.Id)
    try:
        piping(doc).SetOn(False)
    except Exception:
        pass
    doc.Objects.UnselectAll()
    for i in keep:
        doc.Objects.Select(i)


def corners(crv, tol):
    """Vertices of the polyline (arcs/fillets are replaced by the sharp corner)."""
    ok, pl = crv.TryGetPolyline()
    closed = crv.IsClosed
    if ok:
        pts = list(pl)
    else:
        segs = list(crv.DuplicateSegments() or [])
        ang = math.radians(1.0)
        for k, sg in enumerate(segs):
            if sg.IsLinear(tol):
                continue
            if not sg.IsArc(tol):
                return None, closed          # free segment -> general tube
            # an arc is a fillet only if it is tangent to both neighbours
            if not closed and (k == 0 or k == len(segs) - 1):
                return None, closed
            pv, nx = segs[k - 1], segs[(k + 1) % len(segs)]
            if (pv.TangentAtEnd.IsParallelTo(sg.TangentAtStart, ang) != 1 or
                    sg.TangentAtEnd.IsParallelTo(nx.TangentAtStart, ang) != 1):
                return None, closed
        lines = [G.Line(s.PointAtStart, s.PointAtEnd) for s in segs if s.IsLinear(tol)]
        if len(lines) < 1:
            return None, closed
        pts = [lines[0].From]
        n = len(lines)
        for i in range(n - 1 + (1 if closed else 0)):
            a, b = lines[i], lines[(i + 1) % n]
            if a.To.DistanceTo(b.From) <= tol:
                pts.append(a.To)
                continue
            hit, ta, tb = Rhino.Geometry.Intersect.Intersection.LineLine(a, b, tol, False)
            if hit:
                pa, pb = a.PointAt(ta), b.PointAt(tb)
                pts.append((pa + pb) / 2.0)
            else:
                pts.append(a.To)
        if closed:
            pts[0] = pts[-1]
        else:
            pts.append(lines[-1].To)
    # cleanup: duplicate points and aligned points
    clean = []
    for p in pts:
        if not clean or p.DistanceTo(clean[-1]) > tol:
            clean.append(p)
    if closed and len(clean) > 2 and clean[0].DistanceTo(clean[-1]) <= tol:
        clean = clean[:-1]
    i = 1
    while len(clean) > 2 and i < len(clean) - (0 if closed else 1):
        a, p, b = clean[i - 1], clean[i], clean[(i + 1) % len(clean)]
        u, v = p - a, b - p
        u.Unitize(); v.Unitize()
        if u * v > 0.99999:
            clean.pop(i)
        else:
            i += 1
    return clean, closed


def miter_tube(pts, closed, r, tol):
    n = len(pts)
    nseg = n if closed else n - 1
    dirs = []
    for i in range(nseg):
        d = pts[(i + 1) % n] - pts[i]
        d.Unitize()
        dirs.append(d)

    def plane_at(k, d_in, d_out):
        nrm = d_in + d_out
        if nrm.Length < 1e-9:
            nrm = G.Vector3d(d_in)
        nrm.Unitize()
        return G.Plane(pts[k], nrm)

    parts = []
    for i in range(nseg):
        a, b = pts[i], pts[(i + 1) % n]
        d = dirs[i]
        # cutting plane at the start (normal pointing out of the segment = backwards)
        if closed or i > 0:
            ps = plane_at(i, dirs[i - 1], d)
        else:
            ps = G.Plane(a, d)
        if closed or i < nseg - 1:
            pe = plane_at((i + 1) % n, d, dirs[(i + 1) % nseg])
        else:
            pe = G.Plane(b, d)
        ext = []
        for pl in (ps, pe):
            c = abs(pl.Normal * d)
            ext.append(r * (math.sqrt(max(0.0, 1 - c * c)) / max(c, 0.05)) + r)
        start = a - d * ext[0]
        end = b + d * ext[1]
        L = start.DistanceTo(end)
        cyl = G.Cylinder(G.Circle(G.Plane(start, d), r), L)
        brep = cyl.ToBrep(False, False)
        # Trim keeps the part opposite to the normal
        ps_out = G.Plane(ps.Origin, -ps.Normal)
        pe_out = G.Plane(pe.Origin, pe.Normal)
        for cut in (ps_out, pe_out):
            res = brep.Trim(cut, tol)
            if not res or len(res) == 0:
                return None
            brep = res[0]
        parts.append(brep)
    return close_solid(parts, r, tol)


def general_tube(crv, r, tol):
    """Any curve (3D, splines...): tube following the curve,
    mitered at each sharp corner, straight ends."""
    crv = crv.DuplicateCurve()
    closed = crv.IsClosed
    t0, t1 = crv.Domain.T0, crv.Domain.T1
    kinks = []
    t = t0
    while True:
        ok, t = crv.GetNextDiscontinuity(G.Continuity.G1_locus_continuous, t, t1)
        if not ok:
            break
        kinks.append(t)
    kinks = [k for k in kinks if t0 + 1e-9 < k < t1 - 1e-9]
    seam_kink = closed and crv.TangentAtStart.IsParallelTo(crv.TangentAtEnd, math.radians(1)) != 1
    if closed and not kinks and not seam_kink:
        pieces = [crv]
        cyc = True
    else:
        if closed and kinks and not seam_kink:
            crv.ChangeClosedCurveSeam(kinks[0])
            t0, t1 = crv.Domain.T0, crv.Domain.T1
            kinks = []
            t = t0
            while True:
                ok, t = crv.GetNextDiscontinuity(G.Continuity.G1_locus_continuous, t, t1)
                if not ok:
                    break
                kinks.append(t)
            kinks = [k for k in kinks if t0 + 1e-9 < k < t1 - 1e-9]
        pieces = list(crv.Split(kinks)) if kinks else [crv]
        cyc = False
    n = len(pieces)
    out = []
    for i, pc in enumerate(pieces):
        a, b = pc.PointAtStart, pc.PointAtEnd
        ta, tb = pc.TangentAtStart, pc.TangentAtEnd
        if cyc:
            rail = pc
            cuts = []
        else:
            # start plane
            if closed or i > 0:
                prev_t = pieces[i - 1].TangentAtEnd
                nrm = prev_t + ta
                if nrm.Length < 1e-9:
                    nrm = G.Vector3d(ta)
                nrm.Unitize()
            else:
                nrm = G.Vector3d(ta)
            ps = G.Plane(a, -nrm)
            if closed or i < n - 1:
                next_t = pieces[(i + 1) % n].TangentAtStart
                nrm2 = tb + next_t
                if nrm2.Length < 1e-9:
                    nrm2 = G.Vector3d(tb)
                nrm2.Unitize()
            else:
                nrm2 = G.Vector3d(tb)
            pe = G.Plane(b, nrm2)
            ext = []
            for pl, tg in ((ps, ta), (pe, tb)):
                c = abs(pl.Normal * tg)
                ext.append(r * (math.sqrt(max(0.0, 1 - c * c)) / max(c, 0.05)) + r)
            parts = [G.LineCurve(a - ta * ext[0], a), pc, G.LineCurve(b, b + tb * ext[1])]
            j = G.Curve.JoinCurves(parts, tol)
            rail = j[0] if j and len(j) == 1 else pc
            cuts = [(ps, ext[0]), (pe, ext[1])]
        pipes = G.Brep.CreatePipe(rail, r, False, G.PipeCapMode.NONE, True, tol,
                                  math.radians(1))
        if not pipes:
            return None
        brep = pipes[0]
        for cut, ex in cuts:
            brep = local_cut(brep, cut, ex * 1.1, tol)
            if brep is None:
                return None
        out.append(brep)
    return close_solid(out, r, tol)


def local_cut(brep, plane, rad, tol):
    """Cuts the tube with a disc (plane limited to the corner area) and keeps
    the side opposite to the plane normal."""
    # disc just large enough to cut the tube section (ellipse)
    disk = G.Brep.CreatePlanarBreps(G.ArcCurve(G.Circle(plane, rad)), tol)
    if not disk:
        return None
    cutter = disk[0]
    pieces = brep.Split(cutter, tol)
    if not pieces or len(pieces) < 2:
        return brep
    o = plane.Origin
    best, best_score = None, None
    for pc in pieces:
        amp = G.AreaMassProperties.Compute(pc)
        if amp is None:
            continue
        c = amp.Centroid
        side = (c - o) * plane.Normal          # < 0: side kept
        # the piece to discard is small, on the +normal side, near the cut point
        score = (1 if side < 0 else 0, amp.Area)
        if best_score is None or score > best_score:
            best, best_score = pc, score
    return best


def close_solid(parts, r, tol):
    """Joins the segments into a closed solid.
    1) join + flat caps; 2) otherwise cap each segment, then boolean union."""
    for jt in (tol, tol * 10, r * 0.01, r * 0.03):
        joined = G.Brep.JoinBreps(parts, jt)
        if joined and len(joined) == 1:
            b = joined[0]
            if b.IsSolid:
                return [b]
            naked = [e for e in b.Edges if e.Valence == G.EdgeAdjacency.Naked]
            # only the ends may stay open: 0 (closed) or 2 loops
            loops = G.Curve.JoinCurves([e.DuplicateCurve() for e in naked], jt)
            if len(loops) <= 2:
                c = b.CapPlanarHoles(jt)
                if c is not None and c.IsSolid:
                    return [c]
    solids = []
    for pb in parts:
        c = pb.CapPlanarHoles(tol)
        solids.append(c if c is not None else pb)
    if len(solids) > 1 and all(x.IsSolid for x in solids):
        u = G.Brep.CreateBooleanUnion(solids, tol)
        if u:
            return list(u)
    return solids


def main():
    doc = sc.doc
    tol = doc.ModelAbsoluteTolerance
    ids = rs.GetObjects("Curves to turn into mitered tubes", 4, preselect=True)
    if not ids:
        return
    # suggested diameter: the Curve Piping one (or the last tube), editable
    first = doc.Objects.FindId(ids[0])
    r0 = pipe_radius(doc, first)
    default_d = 2 * r0 if r0 else sc.sticky.get("miter_d", 20.0)
    dia = rs.GetReal("Tube diameter", round(default_d, 4), 0.001)
    if not dia:
        return
    sc.sticky["miter_d"] = dia
    r = dia / 2.0
    done = 0
    for cid in ids:
        obj = doc.Objects.FindId(cid)
        pts, closed = corners(obj.Geometry, tol)
        if pts and len(pts) >= 2:
            breps = miter_tube(pts, closed, r, tol)
        else:
            breps = general_tube(obj.Geometry, r, tol)
        if not breps:
            print("Miter: failed on a curve (segment too short for the radius?)")
            continue
        # replaces the previous result of this curve
        for o in list(doc.Objects):
            if o.Attributes.GetUserString("miter_source") == str(cid):
                doc.Objects.Delete(o.Id, True)
        attrs = obj.Attributes.Duplicate()
        attrs.Name = (obj.Name or "Tube") + " miter"
        attrs.SetUserString("miter_source", str(cid))
        attrs.DeleteUserString("blender_name")
        for b in breps:
            doc.Objects.AddBrep(b, attrs)
        obj.Attributes.SetUserString("miter_radius", repr(r))
        obj.CommitChanges()
        pipe_off(doc, obj)
        done += 1
    doc.Views.Redraw()
    print("Mitered tube: {} curve(s)".format(done))


main()

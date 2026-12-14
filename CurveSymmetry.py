#! python3
# SPDX-License-Identifier: MIT  (rhino-subd-tools)
# CrvSym: makes a curve symmetric about an axis without splitting it,
# and keeps the link: move points on one side and the other side follows.
# Suggested alias: CrvSym. Run CurveSymmetryWatch.py at startup to restore links.
import os
import Rhino
import scriptcontext as sc
from Rhino.Geometry import Point3d, Vector3d, Transform, Curve, NurbsCurve
import Rhino.Input.Custom as ric
from Rhino.Commands import Result

KEY = "CrvSym"
LOG = os.path.join(os.environ.get("TEMP", "."), "crvsym.log")


def _log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(msg + "\n")
    except Exception:
        pass


def symmetrize(nc, a, n, side):
    xf = Transform.Mirror(a, n)
    pts = nc.Points
    N = pts.Count
    start_side = 0
    for i in range(N // 2):
        j = N - 1 - i
        di = (pts[i].Location - a) * n
        dj = (pts[j].Location - a) * n
        if di * side >= dj * side:
            src, dst = i, j
            start_side += 1
        else:
            src, dst = j, i
            start_side -= 1
        loc = Point3d(pts[src].Location)
        loc.Transform(xf)
        pts.SetPoint(dst, loc, pts[src].Weight)
    if N % 2 == 1:
        m = N // 2
        loc = pts[m].Location
        loc = loc - n * ((loc - a) * n)
        pts.SetPoint(m, loc, pts[m].Weight)
    K = nc.Knots
    M = K.Count
    lo, hi = K[0], K[M - 1]
    vals = [K[k] for k in range(M)]
    for k in range(M // 2):
        if start_side >= 0:
            vals[M - 1 - k] = lo + hi - vals[k]
        else:
            vals[k] = lo + hi - vals[M - 1 - k]
    if M % 2 == 1:
        vals[M // 2] = (lo + hi) / 2.0
    for k in range(M):
        K[k] = vals[k]


def _pairing(nc):
    """Returns (U, pair): U = number of unique points, pair(i) = mirror index."""
    N = nc.Points.Count
    if nc.IsPeriodic:
        U = N - nc.Degree
        return U, (lambda i: (U - i) % U)
    return N, (lambda i: N - 1 - i)


def _setpt(nc, k, loc, w, periodic=None):
    if periodic is None:
        periodic = nc.IsPeriodic
    nc.Points.SetPoint(k, loc, w)
    if periodic:
        U = nc.Points.Count - nc.Degree
        if k < nc.Degree:
            nc.Points.SetPoint(k + U, loc, w)


def resync(nc, old_pts, a, n):
    """Mirrors the points the user just moved."""
    N = nc.Points.Count
    if len(old_pts) != N or N < 2:
        return False
    per = nc.IsPeriodic
    U, pair = _pairing(nc)
    tol = Rhino.RhinoMath.ZeroTolerance
    moved = [nc.Points[i].Location.DistanceTo(old_pts[i]) > tol for i in range(U)]
    if not any(moved) or all(moved):
        return False
    xf = Transform.Mirror(a, n)
    changed = False
    done = set()
    for i in range(U):
        j = pair(i)
        if i in done:
            continue
        done.add(i); done.add(j)
        if i == j:
            if moved[i]:
                loc = nc.Points[i].Location
                loc = loc - n * ((loc - a) * n)
                _setpt(nc, i, loc, nc.Points[i].Weight, per)
                changed = True
            continue
        if moved[i] == moved[j]:
            continue
        src, dst = (i, j) if moved[i] else (j, i)
        loc = Point3d(nc.Points[src].Location)
        loc.Transform(xf)
        _setpt(nc, dst, loc, nc.Points[src].Weight, per)
        changed = True
    return changed


def _axis(obj):
    s = obj.Attributes.GetUserString(KEY) if obj else None
    if not s:
        return None
    v = [float(x) for x in s.split(",")]
    n = Vector3d(v[3], v[4], v[5])
    n.Unitize()
    return Point3d(v[0], v[1], v[2]), n


def _on_replace(sender, e):
    try:
        if sc.sticky.get("crvsym_busy") or sc.sticky.get("crvsym_auto"):
            return
        newo, oldo = e.NewRhinoObject, e.OldRhinoObject
        if newo is None or oldo is None:
            return
        if not (oldo.Attributes.GetUserString(KEY) or newo.Attributes.GetUserString(KEY)):
            return
        doc = e.Document
        q = sc.sticky.get("crvsym_queue") or []
        if doc.UndoActive or doc.RedoActive:
            # Ctrl+Z / Ctrl+Y: no resync, only a check afterwards
            q.append(("check", e.ObjectId, "_Undo" if doc.UndoActive else "_Redo", doc.RuntimeSerialNumber))
        else:
            oc = oldo.Geometry
            if not isinstance(oc, Curve):
                return
            old_pts = [Point3d(p.Location) for p in oc.ToNurbsCurve().Points]
            q.append(("sync", e.ObjectId, old_pts, doc.RuntimeSerialNumber))
        sc.sticky["crvsym_queue"] = q
    except Exception:
        import traceback
        _log(traceback.format_exc())


def _on_idle(sender, e):
    q = sc.sticky.get("crvsym_queue")
    if not q:
        return
    sc.sticky["crvsym_queue"] = []
    checks_done = set()
    for kind, oid, data, docsn in q:
        try:
            doc = Rhino.RhinoDoc.FromRuntimeSerialNumber(docsn)
            obj = doc.Objects.FindId(oid) if doc else None
            ax = _axis(obj)
            if ax is None or not isinstance(obj.Geometry, Curve):
                continue
            nc = obj.Geometry.ToNurbsCurve()
            if kind == "sync":
                if resync(nc, data, ax[0], ax[1]):
                    sc.sticky["crvsym_busy"] = True
                    try:
                        sn = doc.BeginUndoRecord("CrvSym")
                        doc.Objects.Replace(oid, nc)
                        doc.EndUndoRecord(sn)
                    finally:
                        sc.sticky["crvsym_busy"] = False
                    doc.Views.Redraw()
            elif kind == "check" and oid not in checks_done:
                checks_done.add(oid)
                # a single Ctrl+Z must undo the move AND its mirrored copy
                if not is_point_symmetric(nc, ax[0], ax[1], doc.ModelAbsoluteTolerance):
                    sc.sticky["crvsym_auto"] = True
                    try:
                        Rhino.RhinoApp.RunScript(data, False)
                    finally:
                        sc.sticky["crvsym_auto"] = False
        except Exception:
            import traceback
            _log(traceback.format_exc())
            sc.sticky["crvsym_busy"] = False
            sc.sticky["crvsym_auto"] = False


def _unlink(doc, obj):
    if obj is None or not obj.Attributes.GetUserString(KEY):
        return
    attrs = obj.Attributes.Duplicate()
    attrs.DeleteUserString(KEY)
    doc.Objects.ModifyAttributes(obj, attrs, True)


def unlink_all():
    for doc in Rhino.RhinoDoc.OpenDocuments():
        for o in list(doc.Objects):
            _unlink(doc, o)


def _recording():
    h = Rhino.ApplicationSettings.HistorySettings
    return h.RecordingEnabled or h.RecordNextCommand


def install_watcher():
    old = sc.sticky.get("crvsym_handlers")
    if old:
        try:
            Rhino.RhinoDoc.ReplaceRhinoObject -= old[0]
            Rhino.RhinoApp.Idle -= old[1]
        except Exception:
            pass
    Rhino.RhinoDoc.ReplaceRhinoObject += _on_replace
    Rhino.RhinoApp.Idle += _on_idle
    sc.sticky["crvsym_handlers"] = (_on_replace, _on_idle)
    sc.sticky["crvsym_busy"] = False
    sc.sticky["crvsym_auto"] = False
    sc.sticky["crvsym_queue"] = []


def mirror_merge(nc, a, n, tol):
    """Half shape touching the axis: the control polygon is mirrored.
    Points on the axis become ordinary control points, so the curve crosses
    the axis without a kink. One single curve (closed if both ends touch)."""
    xf = Transform.Mirror(a, n)
    P = [Point3d(nc.Points[i].Location) for i in range(nc.Points.Count)]
    N = len(P)
    ends = []
    for idx in (0, N - 1):
        dist = (P[idx] - a) * n
        on = abs(dist) <= tol
        if on:
            P[idx] = P[idx] - n * dist
        ends.append(on)
    if not any(ends):
        return None

    def m(q):
        r = Point3d(q)
        r.Transform(xf)
        return r

    if ends[0] and ends[1]:
        pts = P + [m(P[k]) for k in range(N - 2, 0, -1)]
        periodic = True
    elif ends[1]:
        pts = P + [m(P[k]) for k in range(N - 2, -1, -1)]
        periodic = False
    else:
        pts = [m(P[k]) for k in range(N - 1, 0, -1)] + P
        periodic = False
    deg = min(nc.Degree, len(pts) - 1)
    return NurbsCurve.Create(periodic, deg, pts)


def is_point_symmetric(nc, a, n, tol):
    xf = Transform.Mirror(a, n)
    U, pair = _pairing(nc)
    for i in range(U):
        q = Point3d(nc.Points[i].Location)
        q.Transform(xf)
        if q.DistanceTo(nc.Points[pair(i)].Location) > tol:
            return False
    return True


def _tag(doc, oid, a, n):
    obj = doc.Objects.FindId(oid)
    attrs = obj.Attributes.Duplicate()
    attrs.SetUserString(KEY, ",".join(str(x) for x in (a.X, a.Y, a.Z, n.X, n.Y, n.Z)))
    doc.Objects.ModifyAttributes(obj, attrs, True)


def main():
    install_watcher()
    record = _recording()
    doc = sc.doc
    tol = doc.ModelAbsoluteTolerance
    go = ric.GetObject()
    go.SetCommandPrompt("Curve to make symmetric")
    go.GeometryFilter = Rhino.DocObjects.ObjectType.Curve
    go.SubObjectSelect = False
    go.Get()
    if go.CommandResult() != Result.Success:
        return
    ref = go.Object(0)
    crv = ref.Curve()
    if crv is None:
        return
    nc = crv.ToNurbsCurve()
    obj = ref.Object()
    if obj is not None and obj.Attributes.GetUserString(KEY):
        if not record:
            _unlink(doc, obj)
            print("Symmetry link removed.")
        else:
            print("This curve is already linked. Run CrvSym with Record History off to remove the link.")
        return
    if nc.IsClosed:
        print("Closed curves are not supported, use an open curve.")
        return

    gp = ric.GetPoint()
    gp.SetCommandPrompt("Start of symmetry axis")
    gp.Get()
    if gp.CommandResult() != Result.Success:
        return
    a = gp.Point()
    gp2 = ric.GetPoint()
    gp2.SetCommandPrompt("End of symmetry axis")
    gp2.SetBasePoint(a, True)
    gp2.DrawLineFromPoint(a, True)
    gp2.Get()
    if gp2.CommandResult() != Result.Success:
        return
    b = gp2.Point()
    cp = doc.Views.ActiveView.ActiveViewport.ConstructionPlane()
    d = b - a
    n = Vector3d.CrossProduct(d, cp.ZAxis)
    if n.IsTiny():
        n = Vector3d.CrossProduct(d, Vector3d.ZAxis)
    if n.IsTiny() or not n.Unitize():
        print("Invalid axis.")
        return

    # Mode 1: half shape touching the axis -> mirror + merge into one curve
    snap_tol = max(tol * 10, nc.GetLength() * 0.002)
    d0 = abs((nc.PointAtStart - a) * n)
    d1 = abs((nc.PointAtEnd - a) * n)
    if d0 <= snap_tol or d1 <= snap_tol:
        full = mirror_merge(nc, a, n, snap_tol)
        kink = False
        if full is None:
            print("Mirror failed.")
            return
        sc.sticky["crvsym_busy"] = True
        try:
            doc.Objects.Replace(ref.ObjectId, full)
            linked = record and is_point_symmetric(full, a, n, tol)
            if linked:
                _tag(doc, ref.ObjectId, a, n)
        finally:
            sc.sticky["crvsym_busy"] = False
        doc.Views.Redraw()
        msg = "Mirrored and merged: one single curve{}.".format(" (closed)" if full.IsClosed else "")
        if kink:
            msg += " Warning: sharp point on the axis (the half shape's tangent is not perpendicular to the axis)."
        msg += " Link active (Record History)." if linked else " No link (Record History is off)."
        print(msg)
        return

    # Mode 2: full curve -> keep one side
    gs = ric.GetPoint()
    gs.SetCommandPrompt("Click the side to keep")
    gs.Get()
    if gs.CommandResult() != Result.Success:
        return
    side = 1 if (gs.Point() - a) * n >= 0 else -1
    symmetrize(nc, a, n, side)
    sc.sticky["crvsym_busy"] = True
    try:
        doc.Objects.Replace(ref.ObjectId, nc)
        if record:
            _tag(doc, ref.ObjectId, a, n)
    finally:
        sc.sticky["crvsym_busy"] = False
    doc.Views.Redraw()
    if record:
        print("Symmetric curve, linked. Turn Record History off to remove the link.")
    else:
        print("Symmetric curve, not linked (Record History is off).")


if __name__ == "__main__":
    main()

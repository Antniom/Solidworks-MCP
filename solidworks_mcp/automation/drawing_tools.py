"""
Drawing views and annotations (one tool, `drawing_annotate`, with an `action`)
------------------------------------------------------------------------------
detail_view, auxiliary_view, broken_out_section, balloons (auto), center_marks, centerlines, note,
gtol (GD&T frame), datum, surface_finish, weld_symbol, sheet_scale, hole_table, cut_list_table, revision_table.
Positions are sheet coordinates in mm (origin = lower-left corner of the sheet), like add_drawing_view.
center / edge / points also accept MODEL points [x, y, z] (mm), converted to the sheet through the view's
model-to-sheet transform, so callers do not have to work out where a feature lands on the sheet.
Requested in the 30 Nov "Assembly & Drawing" report.
"""

import glob
import logging
import os
from typing import Any, Dict, List, Optional

from ..constants import SwErrors, SwDocumentTypes
from ..core.com_compat import get_attr_or_call, get_object_member, null_dispatch

logger = logging.getLogger(__name__)

DRAWING_ACTIONS = ("detail_view", "auxiliary_view", "broken_out_section", "balloons", "center_marks", "centerlines",
                   "note", "gtol", "datum", "surface_finish", "weld_symbol", "sheet_scale", "hole_table", "cut_list_table",
                   "revision_table")
# Entries of the #WELD (ISO) section of gtol.sym, written as <WELD-FILL>. The bare names of the API help are
# stored but draw no glyph.
_WELD = {"fillet": "FILL", "butt": "BUTT", "square_butt": "BUSQ", "v_butt": "BUSV", "bevel_butt": "BUSB",
         "u_butt": "BUSU", "j_butt": "BUSJ", "backing": "BACK", "plug": "PLUG", "spot": "SPOT", "seam": "SEAM"}
_GTOL = {"position": "<IGTOL-POSI>", "flatness": "<IGTOL-FLAT>", "perpendicularity": "<IGTOL-PERP>",
         "parallelism": "<IGTOL-PARAL>", "concentricity": "<IGTOL-CONC>", "circularity": "<IGTOL-CIRC>",
         "cylindricity": "<IGTOL-CYL>", "straightness": "<IGTOL-STRAIGHT>", "profile_surface": "<IGTOL-SPROF>",
         "profile_line": "<IGTOL-LPROF>", "angularity": "<IGTOL-ANGL>", "symmetry": "<IGTOL-SYMM>",
         "runout": "<IGTOL-CRUNOUT>", "total_runout": "<IGTOL-TRUNOUT>"}


def _template(pattern: str) -> Optional[str]:
    for base in (r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\english",):
        hits = sorted(glob.glob(os.path.join(base, pattern)))
        if hits:
            return hits[0]
    return None


class DrawingToolOperations:
    """Mixin: drawing_annotate."""

    def _drawing_doc(self):
        doc, err = self.get_active_doc()
        if err:
            return None, err
        if get_attr_or_call(doc, "GetType") != SwDocumentTypes.swDocDRAWING:
            return None, self._result(False, "This tool needs an active drawing.", SwErrors.swInvalidDocumentType)
        return doc, None

    def _view(self, doc, name: Optional[str]):
        views = self._drawing_views(doc)
        if not views:
            return None
        if not name:
            return views[0]
        for v in views:
            if self._view_name(v) == str(name):
                return v
        return None

    def _model_to_sheet_mm(self, view, p: List[float], unit: Optional[str]) -> List[float]:
        """Sheet point (mm) of a model point (unit) seen in `view`, from IView.ModelToViewTransform.
        ArrayData = rotation rows (9), translation (3), scale: q = s * (p . R) + t (row vectors).
        (IMathUtility.CreatePoint is not reachable under late binding here, so the matrix is applied directly.)"""
        a = [float(v) for v in list(get_attr_or_call(get_attr_or_call(view, "ModelToViewTransform"), "ArrayData"))]
        q = [self._units.to_meters(float(c), unit or "mm") for c in p]
        s_ = a[12] if len(a) > 12 and a[12] else 1.0
        x = s_ * (q[0] * a[0] + q[1] * a[3] + q[2] * a[6]) + a[9]
        y = s_ * (q[0] * a[1] + q[1] * a[4] + q[2] * a[7]) + a[10]
        return [x * 1000.0, y * 1000.0]

    def _annotation_at(self, ann_owner, x_m: float, y_m: float) -> None:
        try:
            ann = get_attr_or_call(ann_owner, "GetAnnotation")
            ann.SetPosition2(x_m, y_m, 0.0)
        except Exception:
            pass

    def drawing_annotate(self, action: str, view: Optional[str] = None, x: Optional[float] = None,
                         y: Optional[float] = None, center: Optional[List[float]] = None, radius: Optional[float] = None,
                         points: Optional[List[List[float]]] = None, scale: Optional[List[float]] = None,
                         label: Optional[str] = None, text: Optional[str] = None, depth: Optional[float] = None,
                         symbol: str = "position", tolerance: Optional[str] = None,
                         datums: Optional[List[str]] = None, roughness: Optional[str] = None,
                         edge: Optional[List[float]] = None, template: Optional[str] = None,
                         unit: Optional[str] = None, size: Optional[str] = None, length: Optional[str] = None,
                         both_sides: bool = False, all_around: bool = False, field_weld: bool = False) -> Dict:
        action = str(action or "").lower()
        if action not in DRAWING_ACTIONS:
            return self._result(False, f"action must be one of: {', '.join(DRAWING_ACTIONS)}", SwErrors.swInvalidParameter)
        try:
            doc, err = self._drawing_doc()
            if err:
                return err
            m = lambda v: self._units.to_meters(float(v), unit or "mm")  # noqa: E731
            xm = m(x) if x is not None else None
            ym = m(y) if y is not None else None
            sheet = get_attr_or_call(doc, "GetCurrentSheet")
            v = self._view(doc, view)
            if view and v is None:
                return self._result(False, f"no view named '{view}' on this sheet; views: "
                                           f"{[self._view_name(w) for w in self._drawing_views(doc)]}", SwErrors.swSelectionError)
            vname = self._view_name(v) if v is not None else None
            n_views0 = len(self._drawing_views(doc))
            # model points [x, y, z] -> sheet [x, y] (mm) through the view
            def to_sheet(p):
                if p is not None and len(p) == 3:
                    if v is None:
                        raise ValueError("model points [x, y, z] need a view")
                    return self._model_to_sheet_mm(v, p, unit)
                return p
            center = to_sheet(center)
            edge = to_sheet(edge)
            if points:
                points = [to_sheet(p) for p in points]
            if radius is not None and center is not None and v is not None:
                try:
                    radius = float(radius) * float(get_attr_or_call(v, "ScaleDecimal"))  # model radius -> sheet
                except Exception:
                    pass

            def select_view():
                doc.ClearSelection2(True)
                return bool(doc.Extension.SelectByID2(vname, "DRAWINGVIEW", 0, 0, 0, False, 0, null_dispatch(), 0))

            def select_edge_in_view():
                if not edge or len(edge) != 2:
                    raise ValueError("edge must be [x, y]: a sheet point (mm) on a model edge in the view")
                doc.ClearSelection2(True)
                if not doc.Extension.SelectByID2("", "EDGE", m(edge[0]), m(edge[1]), 0, False, 0, null_dispatch(), 0):
                    raise LookupError(f"no model edge at sheet point {edge}")

            def new_view_result(what, created):
                n1 = len(self._drawing_views(doc))
                if created is None or n1 <= n_views0:
                    return self._result(False, f"The {what} was not created.", SwErrors.swFeatureError)
                return self._result(True, f"{what} '{self._view_name(created)}' created", SwErrors.swSuccess,
                                    {"created_view_name": self._view_name(created), "view_count": n1})

            if action in ("detail_view", "broken_out_section"):
                if v is None:
                    return self._result(False, f"{action} needs a view", SwErrors.swSelectionError)
                doc.ActivateView(vname)
                sm = doc.SketchManager
                if action == "detail_view":
                    if not center or radius is None or xm is None or ym is None:
                        raise ValueError("detail_view needs center [x, y] (sheet mm), radius, and x, y for the new view")
                    circ = sm.CreateCircleByRadius(m(center[0]), m(center[1]), 0.0, m(radius))
                    if circ is None:
                        raise RuntimeError("could not draw the detail circle")
                    doc.ClearSelection2(True)
                    circ.Select4(False, null_dispatch())
                    s1, s2 = (scale or [2, 1])[:2]
                    dv = doc.CreateDetailViewAt4(xm, ym, 0.0, 0, float(s1), float(s2), str(label or "A"), 1, True,
                                                 False, False, 5)
                    return new_view_result("Detail view", dv)
                if not points or len(points) < 3 or depth is None:
                    raise ValueError("broken_out_section needs points (closed outline, sheet mm, >= 3) and depth")
                import pythoncom
                import win32com.client
                pts = []
                for p in list(points) + [points[0]]:
                    pts += [m(p[0]), m(p[1]), 0.0]
                spl = sm.CreateSpline2(win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, pts), True)
                if spl is None:
                    raise RuntimeError("could not draw the break-out outline")
                doc.ClearSelection2(True)
                spl.Select4(False, null_dispatch())
                ok = doc.CreateBreakOutSection(m(depth))
                doc.ClearSelection2(True)
                if not ok:
                    return self._result(False, "Broken-out section was not created (the outline must lie on the view "
                                               "and the depth must reach material).", SwErrors.swFeatureError)
                return self._result(True, f"Broken-out section in '{vname}', depth {depth}", SwErrors.swSuccess,
                                    {"view": vname})
            if action == "auxiliary_view":
                if xm is None or ym is None:
                    raise ValueError("auxiliary_view needs edge [x, y] on a slanted edge in the parent view, and x, y")
                select_edge_in_view()
                av = doc.CreateAuxiliaryViewAt2(xm, ym, 0.0, False, str(label or "A"), True, False)
                return new_view_result("Auxiliary view", av)
            if action == "balloons":
                if v is None or not select_view():
                    return self._result(False, "balloons needs a view (of an assembly, for item numbers)", SwErrors.swSelectionError)
                opts = get_attr_or_call(doc, "CreateAutoBalloonOptions")
                try:
                    opts.IgnoreMultiple = True
                except Exception:
                    pass
                res = doc.AutoBalloon5(opts)
                n = len(list(res)) if res is not None else 0
                doc.ClearSelection2(True)
                if not n:
                    return self._result(False, "No balloons were added (the view needs a BOM or an assembly with "
                                               "components; insert_bom_table first).", SwErrors.swFeatureError)
                return self._result(True, f"{n} balloon(s) added to '{vname}'", SwErrors.swSuccess, {"balloons": n})
            if action == "center_marks":
                if v is None:
                    return self._result(False, "center_marks needs a view", SwErrors.swSelectionError)
                ok = v.AutoInsertCenterMarks2(7, 11, True, True, True, 0.0025, 0.0025, True, True, 0.0)
                return self._result(bool(ok), f"Center marks {'inserted' if ok else 'not inserted'} in '{vname}'",
                                    SwErrors.swSuccess if ok else SwErrors.swFeatureError, {"view": vname})
            if action == "centerlines":
                # IDrawingDoc.InsertCenterLine2 draws a centreline between two selected edges (or on a selected
                # cylindrical face); it inserts nothing for a whole view.
                if not points or len(points) not in (1, 2):
                    raise ValueError("centerlines needs points: two points on the two edges (or one on a cylinder's "
                                     "silhouette), sheet [x, y] or model [x, y, z]")
                doc.ClearSelection2(True)
                for i, p in enumerate(points):
                    if not doc.Extension.SelectByID2("", "EDGE" if len(points) == 2 else "FACE", m(p[0]), m(p[1]), 0,
                                                     i > 0, 0, null_dispatch(), 0):
                        raise LookupError(f"nothing to pick at sheet point {p}")
                cl = get_attr_or_call(doc, "InsertCenterLine2")
                doc.ClearSelection2(True)
                return self._result(cl is not None, "Centerline " + ("inserted" if cl is not None else "not inserted (pick two "
                                                                    "parallel edges)"),
                                    SwErrors.swSuccess if cl is not None else SwErrors.swFeatureError)
            if action == "note":
                if not text or xm is None or ym is None:
                    raise ValueError("note needs text and x, y")
                doc.ClearSelection2(True)
                note = doc.InsertNote(str(text))
                if note is None:
                    return self._result(False, "note was not created", SwErrors.swFeatureError)
                self._annotation_at(note, xm, ym)
                return self._result(True, f"Note added at ({x}, {y})", SwErrors.swSuccess, {"text": text})
            if action == "gtol":
                if xm is None or ym is None or not tolerance:
                    raise ValueError("gtol needs symbol, tolerance (e.g. '0.05' or '<MOD-DIAM>0.1<MOD-MMC>'), datums, x, y")
                if edge:
                    select_edge_in_view()
                else:
                    doc.ClearSelection2(True)
                g = get_attr_or_call(doc, "InsertGtol")
                if g is None:
                    return self._result(False, "GD&T frame was not created", SwErrors.swFeatureError)
                sym = _GTOL.get(str(symbol).lower(), symbol)
                d = list(datums or []) + ["", "", ""]
                g.SetFrameSymbols2(1, sym, False, "", False, "", "", "", "")
                g.SetFrameValues2(1, str(tolerance), "", d[0], d[1], d[2])
                self._annotation_at(g, xm, ym)
                doc.ClearSelection2(True)
                return self._result(True, f"GD&T {symbol} {tolerance} {'|'.join(x for x in d[:3] if x)} added",
                                    SwErrors.swSuccess, {"symbol": sym})
            if action == "datum":
                select_edge_in_view()
                tag = get_attr_or_call(doc, "InsertDatumTag2")
                if tag is None:
                    return self._result(False, "datum tag was not created (pick a model edge in a view)", SwErrors.swFeatureError)
                if label:
                    try:
                        tag.SetLabel(str(label))
                    except Exception:
                        pass
                if xm is not None and ym is not None:
                    self._annotation_at(tag, xm, ym)
                doc.ClearSelection2(True)
                return self._result(True, f"Datum {label or ''} added", SwErrors.swSuccess, {"label": label})
            if action == "surface_finish":
                if xm is None or ym is None:
                    raise ValueError("surface_finish needs x, y (and edge [x, y] to attach to)")
                if edge:
                    select_edge_in_view()
                sf = doc.Extension.InsertSurfaceFinishSymbol3(1, 1, xm, ym, 0.0, 0, 1, "", "", "", "",
                                                              str(roughness or "Ra 3.2"), "", "")
                doc.ClearSelection2(True)
                return self._result(bool(sf), f"Surface finish {'added' if sf else 'not added'}",
                                    SwErrors.swSuccess if sf else SwErrors.swFeatureError, {"roughness": roughness or "Ra 3.2"})
            if action == "weld_symbol":
                if xm is None or ym is None:
                    raise ValueError("weld_symbol needs edge (the joint), x, y")
                weld = "fillet" if symbol == "position" else str(symbol).lower()  # "position" is the gtol default
                if weld not in _WELD:
                    raise ValueError(f"symbol must be one of: {', '.join(_WELD)}")
                select_edge_in_view()
                ws = get_attr_or_call(doc, "InsertWeldSymbol3")
                if ws is None:
                    return self._result(False, "weld symbol was not created", SwErrors.swFeatureError)
                for top in ((True, False) if both_sides else (True,)):
                    ws.SetText(top, str(size or ""), f"<WELD-{_WELD[weld]}>", str(length or ""), "", 1)
                ws.SetSymmetric(1 if both_sides else 3)  # else: dashed identification line below
                ws.SetPeripheral(bool(all_around))
                ws.SetFieldWeld(2 if field_weld else 1)
                if text:
                    ws.SetProcess(True, str(text), False)
                self._annotation_at(ws, xm, ym)
                doc.ClearSelection2(True)
                got = str(ws.GetText(2) or "")  # swWeldSymbolTextAbove
                ok = bool(got) and int(get_attr_or_call(v, "GetWeldSymbolCount") or 0) > 0 if v is not None else bool(got)
                return self._result(ok, f"Weld symbol {weld} {size or ''} " + ("added" if ok else "has no symbol text"),
                                    SwErrors.swSuccess if ok else SwErrors.swFeatureError, {"symbol": weld, "stored": got})
            if action == "sheet_scale":
                if not scale or len(scale) != 2:
                    raise ValueError("sheet_scale needs scale [numerator, denominator], e.g. [1, 2]")
                ok = sheet.SetScale(float(scale[0]), float(scale[1]), True, False)
                get_attr_or_call(doc, "EditRebuild3")
                sp = list(get_attr_or_call(sheet, "GetProperties2") or [])
                now = [sp[2], sp[3]] if len(sp) > 3 else None
                return self._result(bool(ok) or now == [float(scale[0]), float(scale[1])],
                                    f"Sheet scale {now[0]:g}:{now[1]:g}" if now else "Sheet scale set", SwErrors.swSuccess,
                                    {"scale": now})
            if action in ("hole_table", "cut_list_table", "revision_table"):
                if xm is None or ym is None:
                    raise ValueError(f"{action} needs x, y (table anchor, sheet mm)")
                if action == "revision_table":
                    tpl = template or _template("standard revision block.sldrevtbt")
                    t = sheet.InsertRevisionTable2(False, xm, ym, 1, tpl, 1, True)
                else:
                    if v is None:
                        return self._result(False, f"{action} needs a view", SwErrors.swSelectionError)
                    if action == "cut_list_table":
                        tpl = template or _template("cut list.sldwldtbt")
                        t = v.InsertWeldmentTable(False, xm, ym, 1, "", tpl)
                    else:
                        # hole table: origin = a vertex (edge param: sheet point on it), then the face with the holes
                        if not edge or not points:
                            raise ValueError("hole_table needs edge [x, y] = sheet point at the datum vertex/corner, "
                                             "and points [[x, y]] = a sheet point on the face with the holes")
                        # marks (API help): datum origin vertex 1, hole edges / faces 2
                        doc.ActivateView(vname)
                        doc.ClearSelection2(True)
                        if not doc.Extension.SelectByID2("", "VERTEX", m(edge[0]), m(edge[1]), 0, True, 1, null_dispatch(), 0):
                            raise LookupError(f"no vertex at sheet point {edge} for the datum origin")
                        for p in points:
                            if not doc.Extension.SelectByID2("", "FACE", m(p[0]), m(p[1]), 0, True, 2, null_dispatch(), 0):
                                raise LookupError(f"no face at sheet point {p}")
                        tpl = template or _template("standard hole table--letters.sldholtbt")
                        t = v.InsertHoleTable2(False, xm, ym, 1, "A", tpl)
                doc.ClearSelection2(True)
                if t is None:
                    return self._result(False, f"{action} was not created", SwErrors.swFeatureError)
                rows = None
                for getter in (lambda: get_attr_or_call(t, "RowCount"),
                               lambda: get_attr_or_call(get_attr_or_call(t, "GetTableAnnotations")[0], "RowCount")):
                    try:
                        rows = int(getter())
                        break
                    except Exception:
                        continue
                if action == "hole_table" and rows is not None and rows <= 1:
                    return self._result(False, "The hole table has no holes: points must be on the face that the holes "
                                               "go through, edge on a vertex of that face.", SwErrors.swFeatureError,
                                        {"rows": rows})
                return self._result(True, f"{action.replace('_', ' ')} inserted" + (f" ({rows} rows)" if rows else ""),
                                    SwErrors.swSuccess, {"rows": rows, "template": tpl})
        except (ValueError, LookupError) as e:
            return self._result(False, str(e), SwErrors.swInvalidParameter if isinstance(e, ValueError) else SwErrors.swSelectionError)
        except Exception as e:
            logger.exception("drawing_annotate")
            return self._result(False, f"drawing_annotate {action} error: {e}", SwErrors.swGeneralError)
        return self._result(False, "unhandled", SwErrors.swInvalidParameter)

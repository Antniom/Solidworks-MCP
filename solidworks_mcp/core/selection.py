"""
Declarative Selection Resolver
------------------------------
Provides robust, reproducible entity selection across geometry changes.
Replaces brittle index/state-based selection with declarative targets:
- By semantic name ("Front Plane", "Boss-Extrude1")
- By 3D coordinate point with explicit units
- By topology and geometric filtering (e.g. normal vector, highest planar face, cylindrical faces)
- With explicit selection marks for multi-entity operations (e.g. mate profiles, fillets)
"""

import math
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

try:
    import win32com.client
    import pythoncom
    HAS_PYWIN32 = True
except ImportError:
    HAS_PYWIN32 = False

from solidworks_mcp.core.com_compat import get_attr_or_call


@dataclass
class SelectionTarget:
    """Declarative specification for an entity to select."""
    target_type: str = "face"  # plane, feature, face, edge, vertex, body
    name: Optional[str] = None
    point: Optional[List[float]] = None  # [x, y, z]
    unit: str = "mm"
    normal: Optional[List[float]] = None  # [nx, ny, nz] for planar faces
    mark: int = 0
    append: bool = False
    direction: Optional[str] = None  # top, bottom, front, back, left, right


@dataclass
class SelectionResult:
    """Outcome of a declarative selection operation."""
    success: bool
    target_type: str
    matched_name: Optional[str] = None
    mark: int = 0
    point_m: Optional[List[float]] = None
    message: str = ""
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "target_type": self.target_type,
            "matched_name": self.matched_name,
            "mark": self.mark,
            "point_m": self.point_m,
            "message": self.message,
            "error": self.error,
        }


_STANDARD_PLANES = ("Front Plane", "Top Plane", "Right Plane")


def standard_plane_name(doc: Any, plane_name: str) -> str:
    """
    The name the document really uses for a standard plane. Localised SolidWorks names them
    differently ("Piano frontale", "Ebene vorne", "Plan de face"...), so "Front Plane" cannot be
    selected by name there. The default planes are the first three RefPlane features, in the order
    Front, Top, Right. Any other name is returned unchanged.
    """
    if plane_name not in _STANDARD_PLANES or doc is None:
        return plane_name
    try:
        if doc.FeatureByName(plane_name) is not None:
            return plane_name
    except Exception:
        pass
    try:
        from .com_compat import get_object_member
        planes = []
        f = get_object_member(doc, "FirstFeature")
        guard = 0
        while f is not None and len(planes) < 3 and guard < 200:
            guard += 1
            if get_attr_or_call(f, "GetTypeName2") == "RefPlane":
                planes.append(str(f.Name))
            f = get_object_member(f, "GetNextFeature")
        idx = _STANDARD_PLANES.index(plane_name)
        if len(planes) > idx:
            return planes[idx]
    except Exception as e:
        logger.debug(f"standard_plane_name({plane_name}) failed: {e}")
    return plane_name


class DeclarativeSelectionResolver:
    """Resolves high-level declarative selection targets to live COM selections."""

    PLANE_MAP = {
        "front": "Front Plane",
        "top": "Top Plane",
        "right": "Right Plane",
        "front plane": "Front Plane",
        "top plane": "Top Plane",
        "right plane": "Right Plane",
    }

    DIRECTION_NORMALS = {
        "top": (0.0, 1.0, 0.0),
        "+y": (0.0, 1.0, 0.0),
        "y": (0.0, 1.0, 0.0),
        "bottom": (0.0, -1.0, 0.0),
        "-y": (0.0, -1.0, 0.0),
        "front": (0.0, 0.0, 1.0),
        "+z": (0.0, 0.0, 1.0),
        "z": (0.0, 0.0, 1.0),
        "back": (0.0, 0.0, -1.0),
        "-z": (0.0, 0.0, -1.0),
        "right": (1.0, 0.0, 0.0),
        "+x": (1.0, 0.0, 0.0),
        "x": (1.0, 0.0, 0.0),
        "left": (-1.0, 0.0, 0.0),
        "-x": (-1.0, 0.0, 0.0),
    }

    # Named directions resolve against the document's own reference planes, because part
    # templates differ (this install's template is Z-up: Top Plane normal = +Z, not +Y).
    _NAMED_DIRECTION_PLANES = {
        "top": ("Top Plane", 1.0), "bottom": ("Top Plane", -1.0),
        "front": ("Front Plane", 1.0), "back": ("Front Plane", -1.0),
        "right": ("Right Plane", 1.0), "left": ("Right Plane", -1.0),
    }

    @classmethod
    def template_direction_normal(cls, doc: Any, direction: str) -> Optional[Tuple[float, float, float]]:
        """Normal of the named direction taken from the document's Top/Front/Right planes."""
        spec = cls._NAMED_DIRECTION_PLANES.get((direction or "").lower())
        if spec is None or doc is None:
            return None
        plane_name, sign = spec
        try:
            feat = doc.FeatureByName(standard_plane_name(doc, plane_name))
            if feat is None:
                return None
            ref_plane = get_attr_or_call(feat, "GetSpecificFeature2")
            xform = get_attr_or_call(ref_plane, "Transform") if ref_plane is not None else None
            arr = get_attr_or_call(xform, "ArrayData") if xform is not None else None
            if not arr or len(arr) < 9:
                return None
            # MathTransform uses row vectors: elements 6..8 are the image of the plane's Z axis.
            n = [float(arr[6]), float(arr[7]), float(arr[8])]
            mag = math.sqrt(sum(c * c for c in n))
            if mag < 0.5:
                return None
            return tuple(sign * c / mag for c in n)
        except Exception as e:
            logger.debug(f"template_direction_normal({direction}) failed: {e}")
            return None

    @classmethod
    def resolve_and_select(
        cls,
        doc: Any,
        target: SelectionTarget,
        unit_converter: Optional[Any] = None,
    ) -> SelectionResult:
        """
        Execute declarative selection against the active document.
        """
        if doc is None:
            return SelectionResult(
                success=False,
                target_type=target.target_type,
                error="No active document provided for selection.",
            )

        if not target.append:
            try:
                doc.ClearSelection2(True)
            except Exception as e:
                logger.debug(f"ClearSelection2 warning: {e}")

        # 1. Plane selection
        if target.target_type.lower() in ("plane", "refplane"):
            return cls._select_plane(doc, target)

        # 2. Feature selection by name
        if target.target_type.lower() == "feature":
            return cls._select_feature(doc, target)

        # 3. Coordinate point selection (Face, Edge, Vertex)
        if target.point is not None:
            return cls._select_by_point(doc, target, unit_converter)

        # 4. Face selection by filter (direction / normal)
        if target.target_type.lower() == "face" and (target.direction or target.normal):
            return cls._select_face_by_filter(doc, target)

        # 5. Direct name fallback
        if target.name:
            return cls._select_by_name(doc, target)

        return SelectionResult(
            success=False,
            target_type=target.target_type,
            error="Target must specify 'name', 'point', or 'direction/normal'.",
        )

    @classmethod
    def _select_plane(cls, doc: Any, target: SelectionTarget) -> SelectionResult:
        raw_name = (target.name or "front").strip().lower()
        plane_name = standard_plane_name(doc, cls.PLANE_MAP.get(raw_name, target.name or "Front Plane"))

        null_callout = win32com.client.VARIANT(pythoncom.VT_DISPATCH, None) if HAS_PYWIN32 else None
        try:
            ok = doc.Extension.SelectByID2(
                plane_name, "PLANE", 0.0, 0.0, 0.0, target.append, target.mark, null_callout, 0
            )
            if ok:
                return SelectionResult(
                    success=True,
                    target_type="plane",
                    matched_name=plane_name,
                    mark=target.mark,
                    message=f"Selected plane '{plane_name}'",
                )
            return SelectionResult(
                success=False,
                target_type="plane",
                matched_name=plane_name,
                error=f"SelectByID2 failed for plane '{plane_name}'",
            )
        except Exception as e:
            return SelectionResult(
                success=False,
                target_type="plane",
                matched_name=plane_name,
                error=f"Plane selection exception: {e}",
            )

    @classmethod
    def _select_feature(cls, doc: Any, target: SelectionTarget) -> SelectionResult:
        if not target.name:
            return SelectionResult(
                success=False,
                target_type="feature",
                error="Feature selection requires target 'name'.",
            )

        null_callout = win32com.client.VARIANT(pythoncom.VT_DISPATCH, None) if HAS_PYWIN32 else None
        try:
            # Select the feature object itself: works for every feature type. SelectByID2 with
            # "BODYFEATURE" cannot select sketches, planes or folders (MCP-004).
            ok = False
            try:
                feat = doc.FeatureByName(target.name)
                if feat is not None:
                    ok = bool(feat.Select2(target.append, target.mark))
            except Exception as fe:
                logger.debug(f"FeatureByName/Select2 for '{target.name}' failed: {fe}")
            if not ok:
                for sel_type in ("BODYFEATURE", "SKETCH", "PLANE", "AXIS", ""):
                    if doc.Extension.SelectByID2(
                        target.name, sel_type, 0.0, 0.0, 0.0, target.append, target.mark, null_callout, 0
                    ):
                        ok = True
                        break
            if ok:
                return SelectionResult(
                    success=True,
                    target_type="feature",
                    matched_name=target.name,
                    mark=target.mark,
                    message=f"Selected feature '{target.name}'",
                )
            return SelectionResult(
                success=False,
                target_type="feature",
                matched_name=target.name,
                error=f"SelectByID2 failed for feature '{target.name}'",
            )
        except Exception as e:
            return SelectionResult(
                success=False,
                target_type="feature",
                matched_name=target.name,
                error=f"Feature selection exception: {e}",
            )

    @staticmethod
    def _face_point_distance(face: Any, xm: float, ym: float, zm: float) -> float:
        fn = getattr(face, "GetClosestPointOn", None)
        r = fn(xm, ym, zm) if callable(fn) else None
        if not r or len(r) < 3:
            return float("inf")
        return ((r[0] - xm) ** 2 + (r[1] - ym) ** 2 + (r[2] - zm) ** 2) ** 0.5

    @classmethod
    def _verify_face_at_point(cls, doc: Any, xm: float, ym: float, zm: float, target: SelectionTarget):
        """Return a SelectionResult if the ray-picked face had to be replaced (or the pick must fail),
        None when the picked face already contains the point or the check does not apply (MCP-094)."""
        tol = 1e-5  # 0.01 mm
        try:
            gb = getattr(doc, "GetBodies2", None)
            bodies = gb(0, False) if callable(gb) else None
        except Exception:
            bodies = None
        if not bodies:
            return None  # assemblies / drawings: no part bodies to check against
        try:
            sm = doc.SelectionManager
            n = int(sm.GetSelectedObjectCount2(-1))
            picked = sm.GetSelectedObject6(n, -1) if n else None
        except Exception:
            return None
        if picked is not None and cls._face_point_distance(picked, xm, ym, zm) <= tol:
            return None
        best, best_d = None, float("inf")
        for body in bodies:
            gf = getattr(body, "GetFaces", None)
            faces = gf() if callable(gf) else gf
            for f in faces or ():
                d = cls._face_point_distance(f, xm, ym, zm)
                if d < best_d:
                    best, best_d = f, d
        picked_d = cls._face_point_distance(picked, xm, ym, zm) if picked is not None else float("inf")
        try:
            sm.DeSelect2(n, -1)
        except Exception:
            pass
        if best is None or best_d > tol:
            return SelectionResult(
                success=False,
                target_type=target.target_type,
                point_m=[xm, ym, zm],
                error=(f"No face passes through ({xm*1000:.2f}, {ym*1000:.2f}, {zm*1000:.2f}) mm: the nearest is "
                       f"{best_d*1000:.3f} mm away (the view ray hit a face {picked_d*1000:.3f} mm away). "
                       "Give a point on the face, e.g. from list_topology."),
            )
        if not best.Select2(target.append, target.mark):
            return SelectionResult(success=False, target_type=target.target_type, point_m=[xm, ym, zm],
                                   error="The face through the point was found but could not be selected")
        return SelectionResult(
            success=True,
            target_type=target.target_type,
            point_m=[xm, ym, zm],
            mark=target.mark,
            message=(f"Selected the face through ({xm*1000:.2f}, {ym*1000:.2f}, {zm*1000:.2f}) mm (the view ray first "
                     f"hit another face {picked_d*1000:.2f} mm away)"),
        )

    @classmethod
    def _select_by_point(
        cls,
        doc: Any,
        target: SelectionTarget,
        unit_converter: Optional[Any] = None,
    ) -> SelectionResult:
        # Convert coords to meters
        coords = list(target.point)
        scale = 0.001  # default mm to meters
        unit_str = (target.unit or "mm").lower()
        if unit_str == "inch":
            scale = 0.0254
        elif unit_str in ("m", "meter"):
            scale = 1.0
        elif unit_str == "cm":
            scale = 0.01

        xm, ym, zm = [float(c) * scale for c in coords[:3]]
        type_str = target.target_type.upper()
        if type_str not in ("FACE", "EDGE", "VERTEX", "BODY"):
            type_str = "FACE"

        null_callout = win32com.client.VARIANT(pythoncom.VT_DISPATCH, None) if HAS_PYWIN32 else None
        try:
            ok = doc.Extension.SelectByID2(
                "", type_str, xm, ym, zm, target.append, target.mark, null_callout, 0
            )
            if ok and type_str == "FACE":
                # SelectByID2 picks along the view ray: a face hidden behind another one (a bottom face seen
                # from above) loses to the face in front, which can be far from the point (MCP-094). In a part,
                # check that the picked face passes through the point and otherwise take the face that does.
                fixed = cls._verify_face_at_point(doc, xm, ym, zm, target)
                if fixed is not None:
                    return fixed
            if ok:
                return SelectionResult(
                    success=True,
                    target_type=target.target_type,
                    point_m=[xm, ym, zm],
                    mark=target.mark,
                    message=f"Selected {type_str} at point ({xm*1000:.2f}, {ym*1000:.2f}, {zm*1000:.2f}) mm",
                )

            # Fallback: scan solid bodies for a face containing or closest to this point
            if type_str == "FACE":
                bodies = doc.GetBodies2(0, False) if callable(getattr(doc, "GetBodies2", None)) else getattr(doc, "GetBodies2", None)
                if bodies:
                    best_f = None
                    best_dist = float("inf")
                    for body in bodies:
                        faces = body.GetFaces() if callable(getattr(body, "GetFaces", None)) else getattr(body, "GetFaces", None)
                        if not faces:
                            continue
                        for f in faces:
                            box = getattr(f, "GetBox", None)
                            if callable(box):
                                box = box()
                            if box and len(box) >= 6:
                                dx = max(box[0] - xm, 0, xm - box[3])
                                dy = max(box[1] - ym, 0, ym - box[4])
                                dz = max(box[2] - zm, 0, zm - box[5])
                                d = dx * dx + dy * dy + dz * dz
                                if d < best_dist:
                                    best_dist = d
                                    best_f = f
                    if best_f and best_dist < 1e-4:
                        if best_f.Select2(target.append, target.mark):
                            return SelectionResult(
                                success=True,
                                target_type=target.target_type,
                                point_m=[xm, ym, zm],
                                mark=target.mark,
                                message=f"Selected face near point ({xm*1000:.2f}, {ym*1000:.2f}, {zm*1000:.2f}) mm via geometry fallback",
                            )

            return SelectionResult(
                success=False,
                target_type=target.target_type,
                point_m=[xm, ym, zm],
                error=f"No {type_str} intersected ray at point ({xm*1000:.2f}, {ym*1000:.2f}, {zm*1000:.2f}) mm",
            )
        except Exception as e:
            return SelectionResult(
                success=False,
                target_type=target.target_type,
                point_m=[xm, ym, zm],
                error=f"Point selection exception: {e}",
            )

    @classmethod
    def _select_face_by_filter(cls, doc: Any, target: SelectionTarget) -> SelectionResult:
        """Finds face matching direction/normal vector across solid bodies and selects it."""
        desired_normal = None
        if target.direction and target.direction.lower() in cls.DIRECTION_NORMALS:
            desired_normal = cls.template_direction_normal(doc, target.direction.lower()) \
                or cls.DIRECTION_NORMALS[target.direction.lower()]
        elif target.normal and len(target.normal) >= 3:
            mag = math.sqrt(sum(c * c for c in target.normal[:3]))
            if mag > 1e-6:
                desired_normal = tuple(c / mag for c in target.normal[:3])

        if not desired_normal:
            return SelectionResult(
                success=False,
                target_type="face",
                error="Invalid direction or normal vector specified.",
            )

        try:
            bodies = doc.GetBodies2(0, False)
            if not bodies:
                return SelectionResult(
                    success=False,
                    target_type="face",
                    error="No solid bodies found in active model.",
                )

            best_face = None
            best_pos_score = -float("inf")
            best_center = None

            for body in bodies:
                faces = None
                try:
                    faces = get_attr_or_call(body, "GetFaces")
                except Exception:
                    continue
                if not faces:
                    continue

                for face in faces:
                    try:
                        surface_obj = get_attr_or_call(face, "GetSurface")
                    except Exception:
                        continue
                    if surface_obj is None:
                        continue

                    # Check planar
                    try:
                        is_plane = get_attr_or_call(surface_obj, "IsPlane")
                    except Exception:
                        continue
                    if not is_plane:
                        continue

                    # Planar normal - use GetPlaneParams() with PlaneParams fallback
                    # ISurface exposes PlaneParams as a property; get_attr_or_call returns
                    # None (it does not raise) for a missing member, so try both by value.
                    params = None
                    for member in ("PlaneParams", "GetPlaneParams"):
                        try:
                            params = get_attr_or_call(surface_obj, member)
                        except Exception:
                            params = None
                        if params is not None and not callable(params):
                            break
                        params = None

                    if not params or len(params) < 3:
                        continue

                    normal = (params[0], params[1], params[2])
                    # Planar face normal is parallel to desired normal if abs(dot) > 0.9
                    parallel_dot = sum(a * b for a, b in zip(normal, desired_normal))
                    if abs(parallel_dot) > 0.9:
                        try:
                            box = get_attr_or_call(face, "GetBox")
                            if box and len(box) >= 6:
                                center = [(box[0] + box[3]) / 2, (box[1] + box[4]) / 2, (box[2] + box[5]) / 2]
                                pos_score = sum(c * d for c, d in zip(center, desired_normal))
                                if pos_score > best_pos_score:
                                    best_pos_score = pos_score
                                    best_face = face
                                    best_center = center
                        except Exception:
                            pass

            if best_face is not None:
                # Select the face directly
                ok = best_face.Select2(target.append, target.mark)
                if ok:
                    return SelectionResult(
                        success=True,
                        target_type="face",
                        matched_name="PlanarFace",
                        mark=target.mark,
                        point_m=best_center,
                        message=f"Selected planar face matching direction '{target.direction or target.normal}'",
                    )
                return SelectionResult(
                    success=False,
                    target_type="face",
                    error="Face found but Select2() returned False.",
                )

            return SelectionResult(
                success=False,
                target_type="face",
                error=f"No planar face matched normal {desired_normal}.",
            )
        except Exception as e:
            return SelectionResult(
                success=False,
                target_type="face",
                error=f"Face filter selection exception: {e}",
            )

    @classmethod
    def _select_by_name(cls, doc: Any, target: SelectionTarget) -> SelectionResult:
        null_callout = win32com.client.VARIANT(pythoncom.VT_DISPATCH, None) if HAS_PYWIN32 else None
        type_str = target.target_type.upper()
        try:
            ok = doc.Extension.SelectByID2(
                target.name, type_str, 0.0, 0.0, 0.0, target.append, target.mark, null_callout, 0
            )
            if ok:
                return SelectionResult(
                    success=True,
                    target_type=target.target_type,
                    matched_name=target.name,
                    mark=target.mark,
                    message=f"Selected {type_str} '{target.name}'",
                )
            return SelectionResult(
                success=False,
                target_type=target.target_type,
                matched_name=target.name,
                error=f"SelectByID2 failed for {type_str} '{target.name}'",
            )
        except Exception as e:
            return SelectionResult(
                success=False,
                target_type=target.target_type,
                matched_name=target.name,
                error=f"Selection exception: {e}",
            )

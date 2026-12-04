"""
Body operations: scale (mold shrinkage compensation and resizing).
"""

import logging
import traceback
from typing import Any, Dict, List, Optional

from ..constants import SwErrors
from ..core.com_compat import get_attr_or_call, null_dispatch

logger = logging.getLogger(__name__)

_SCALE_ABOUT = {"centroid": 0, "origin": 1}  # swScaleType_e


class BodyOperations:
    """Mixin: scale_body."""

    def _scale_target_bodies(self, doc: Any) -> List[Any]:
        try:
            return list(get_attr_or_call(doc, "GetBodies2", 0, True) or [])  # swSolidBody, visible only
        except Exception:
            return []

    @staticmethod
    def _scale_bodies_box_mm(bodies: List[Any]) -> Optional[List[float]]:
        lo, hi = [float("inf")] * 3, [float("-inf")] * 3
        for b in bodies:
            box = get_attr_or_call(b, "GetBodyBox")
            if not box:
                continue
            for i in range(3):
                lo[i] = min(lo[i], float(box[i]) * 1000.0)
                hi[i] = max(hi[i], float(box[i + 3]) * 1000.0)
        return None if lo[0] == float("inf") else [round(v, 4) for v in lo + hi]

    def scale_body(self, scale: Optional[float] = None, scale_x: Optional[float] = None,
                   scale_y: Optional[float] = None, scale_z: Optional[float] = None,
                   about: str = "origin", bodies: Optional[List[str]] = None) -> Dict:
        """
        Scale solid bodies with a Scale feature (IFeatureManager.InsertScale): one factor for all axes,
        or separate x/y/z factors, about the model origin or each body's centroid. Typical use: mold
        shrinkage compensation, e.g. 1.015 for 1.5 % PP shrinkage.
        """
        try:
            doc, err = self.get_active_doc()
            if err:
                return err
            if self.get_document_type(doc) != "Part":
                return self._result(False, "scale_body needs a part document", SwErrors.swInvalidDocumentType)
            per_axis = any(v is not None for v in (scale_x, scale_y, scale_z))
            if scale is None and not per_axis:
                return self._result(False, "Give scale (all axes) or scale_x / scale_y / scale_z", SwErrors.swInvalidParameter)
            if scale is not None and per_axis:
                return self._result(False, "Give either scale or scale_x/y/z, not both", SwErrors.swInvalidParameter)
            sx = sy = sz = float(scale) if scale is not None else 1.0
            if per_axis:
                sx, sy, sz = (float(v) if v is not None else 1.0 for v in (scale_x, scale_y, scale_z))
            if min(sx, sy, sz) <= 0:
                return self._result(False, "Scale factors must be greater than 0", SwErrors.swInvalidParameter)
            about_key = str(about or "origin").strip().lower()
            if about_key not in _SCALE_ABOUT:
                return self._result(False, "about must be 'origin' or 'centroid'", SwErrors.swInvalidParameter)

            all_bodies = self._scale_target_bodies(doc)
            if not all_bodies:
                return self._result(False, "The part has no solid body to scale", SwErrors.swFeatureError)
            if bodies:
                wanted = {str(b).strip().lower() for b in bodies}
                targets = [b for b in all_bodies if str(get_attr_or_call(b, "Name")).lower() in wanted]
                missing = wanted - {str(get_attr_or_call(b, "Name")).lower() for b in targets}
                if missing:
                    names = [str(get_attr_or_call(b, "Name")) for b in all_bodies]
                    return self._result(False, f"No solid body named {sorted(missing)}. Bodies: {names}",
                                        SwErrors.swSelectionError)
            else:
                targets = all_bodies
            box_before = self._scale_bodies_box_mm(targets)

            doc.ClearSelection2(True)
            sd = get_attr_or_call(doc.SelectionManager, "CreateSelectData")  # IBody2.Select2 needs one
            for i, b in enumerate(targets):
                if not b.Select2(i > 0, sd):
                    return self._result(False, f"Could not select body {get_attr_or_call(b, 'Name')}",
                                        SwErrors.swSelectionError)
            uniform = not per_axis
            feat = doc.FeatureManager.InsertScale(_SCALE_ABOUT[about_key], uniform, sx, sy, sz)
            doc.ClearSelection2(True)
            if feat is None:
                return self._result(False, "SolidWorks did not create the Scale feature", SwErrors.swFeatureError)
            get_attr_or_call(doc, "EditRebuild3")
            after_bodies = self._scale_target_bodies(doc)
            if bodies:
                names = {str(get_attr_or_call(b, "Name")).lower() for b in targets}
                after_bodies = [b for b in after_bodies if str(get_attr_or_call(b, "Name")).lower() in names] or after_bodies
            box_after = self._scale_bodies_box_mm(after_bodies)

            data: Dict[str, Any] = {"feature_name": str(feat.Name), "about": about_key, "factors": [sx, sy, sz],
                                    "bodies": [str(get_attr_or_call(b, "Name")) for b in targets],
                                    "bbox_before_mm": box_before, "bbox_after_mm": box_after}
            if box_before and box_after:
                size_b = [box_before[i + 3] - box_before[i] for i in range(3)]
                size_a = [box_after[i + 3] - box_after[i] for i in range(3)]
                ratios = [round(a / b, 6) if b > 1e-9 else None for a, b in zip(size_a, size_b)]
                data["size_ratio_xyz"] = ratios
                bad = [axis for axis, r, f in zip("xyz", ratios, (sx, sy, sz)) if r is not None and abs(r - f) > 1e-4]
                if bad:
                    return self._result(False, f"Scale feature '{feat.Name}' was created but the size changed by "
                                               f"{ratios} instead of {[sx, sy, sz]} (axes {bad}).",
                                        SwErrors.swFeatureError, data)
            return self._result(True, f"Scaled {len(targets)} body/bodies by {[sx, sy, sz]} about the {about_key}: "
                                      f"'{feat.Name}'", SwErrors.swSuccess, data)
        except Exception as e:
            logger.error(f"scale_body error: {e}\n{traceback.format_exc()}")
            return self._result(False, f"scale_body error: {e}", SwErrors.swFeatureError)

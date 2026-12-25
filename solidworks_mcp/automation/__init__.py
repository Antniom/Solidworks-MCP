"""
SolidWorks Automation Package
-----------------------------
Complete automation class combining all operations.
"""

from .base import (
    SolidWorksAutomation as _BaseAutomation,
    get_process_details,
    get_running_app,
    launch_solidworks,
    find_sldworks_pids,
)
from .documents import DocumentOperations
from .sketches import SketchOperations
from .features import FeatureOperations
from .inspection import InspectionOperations
from .assemblies import AssemblyOperations
from .drawings import DrawingOperations
from .simulation import SimulationOperations
from .thermal import ThermalOperations
from .toolbox import ToolboxOperations
from .diagnostics import DiagnosticOperations
from .sheet_metal import SheetMetalOperations
from .sketch_constraints import SketchConstraintOperations
from .reference_geometry import ReferenceGeometryOperations
from .body_ops import BodyOperations
from .sketch_tools import SketchToolOperations
from .features3d import Feature3DOperations
from .surfaces import SurfaceOperations
from .fabrication import FabricationOperations
from .evaluate import EvaluateOperations
from .assembly_tools import AssemblyToolOperations
from .drawing_tools import DrawingToolOperations
from .fea_extras import FeaExtraOperations
from .motion_tools import MotionToolOperations
from .sustainability import SustainabilityOperations
from .addin_tools import AddinToolOperations


class SolidWorksAutomation(_BaseAutomation, DocumentOperations,
                           SketchOperations, FeatureOperations,
                           InspectionOperations, AssemblyOperations,
                           DrawingOperations, SimulationOperations, ThermalOperations, ToolboxOperations,
                           DiagnosticOperations, SheetMetalOperations,
                           SketchConstraintOperations, ReferenceGeometryOperations,
                           BodyOperations, SketchToolOperations, Feature3DOperations,
                           SurfaceOperations, FabricationOperations,
                           EvaluateOperations, AssemblyToolOperations,
                           DrawingToolOperations, FeaExtraOperations,
                           MotionToolOperations, SustainabilityOperations,
                           AddinToolOperations):
    """
    Complete SolidWorks automation class
    
    Combines all operation mixins:
    - Base: Connection, document access, utilities, STA COM worker
    - Documents: Create, open, save, close documents
    - Sketches: Create sketches, draw 2D geometry
    - Features: Extrude, cut, fillet, chamfer
    - Inspection: Geometry inspection, verification, selection, viewport capture
    - Assemblies: Component insertion, mates, interference detection, component listing
    - Drawings: Drawing creation from models, views, and PDF/DXF/DWG export
    - Simulation: FEA studies, materials, fixtures, loads, meshing, solver, results
    - Diagnostics: Dialog inspection, dismissal, dynamic add-ins, rebuild error checks
    """
    pass


__all__ = [
    "SolidWorksAutomation",
    "get_running_app",
    "launch_solidworks",
    "get_process_details",
    "find_sldworks_pids",
    "DocumentOperations",
    "SketchOperations", 
    "FeatureOperations",
    "InspectionOperations",
    "AssemblyOperations",
    "DrawingOperations",
    "SimulationOperations",
    "ThermalOperations",
    "DiagnosticOperations",
    "SheetMetalOperations",
    "SketchConstraintOperations",
    "ReferenceGeometryOperations",
]

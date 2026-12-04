"""
SolidWorks Capabilities Inspector
---------------------------------
Discovers and reports runtime capabilities: SOLIDWORKS version, build,
installed add-ins, active session health, STA worker state, and active document diagnostics.
"""

import os
from typing import Any, Dict, List, Optional

from .com_worker import get_sta_worker
from ..utils import get_solidworks_info


def discover_registered_addins() -> List[Dict[str, str]]:
    """
    Every SolidWorks add-in registered on this PC, from HKLM\\SOFTWARE\\SolidWorks\\AddIns and the
    per-version ...\\SOLIDWORKS <year>\\Addins keys: [{title, description, clsid, dll}]. `dll` is the
    file LoadAddIn needs (the CodeBase of a .NET add-in, whose InprocServer32 is mscoree.dll).
    """
    try:
        import winreg
    except ImportError:
        return []

    def _val(key, name=None):
        try:
            return str(winreg.QueryValueEx(key, name or "")[0])
        except OSError:
            return ""

    roots = [r"SOFTWARE\SolidWorks\AddIns"]
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\SolidWorks") as sw:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(sw, i)
                except OSError:
                    break
                i += 1
                if sub.upper().startswith("SOLIDWORKS 2"):
                    roots.append(rf"SOFTWARE\SolidWorks\{sub}\Addins")
    except OSError:
        pass

    found: Dict[str, Dict[str, str]] = {}
    for root in roots:
        try:
            base = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root)
        except OSError:
            continue
        with base:
            i = 0
            while True:
                try:
                    clsid = winreg.EnumKey(base, i)
                except OSError:
                    break
                i += 1
                if clsid.upper() in found:
                    continue
                try:
                    with winreg.OpenKey(base, clsid) as k:
                        title, desc = _val(k, "Title"), _val(k, "Description")
                except OSError:
                    continue
                dll = ""
                try:
                    with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\InprocServer32") as k:
                        dll = _val(k)
                        if dll.lower().endswith("mscoree.dll"):
                            code_base = _val(k, "CodeBase")
                            if code_base:
                                dll = code_base.replace("file:///", "").replace("/", "\\")
                except OSError:
                    pass
                found[clsid.upper()] = {"title": title or clsid, "description": desc, "clsid": clsid, "dll": dll}
    return sorted(found.values(), key=lambda a: a["title"].lower())


class CapabilityInspector:
    """Discovers and formats SolidWorks system capabilities and runtime state."""

    # Candidate ProgIDs per add-in (first registered one wins). The previous single
    # ProgIDs (e.g. "SldWorks.SimulationAddin") do not exist, so every add-in showed
    # as not loaded even while Simulation was running studies.
    ADDINS_TO_CHECK = {
        "simulation": {
            "prog_ids": ["CosmosWorks.CosmosWorks", "SldWorks.Simulation"],
            "name": "SOLIDWORKS Simulation (COSMOSWorks)",
        },
        "toolbox": {
            "prog_ids": ["swBrowser.Browser", "SWBrowser.SWBrowserAddIn", "Toolbox.Addin"],
            "name": "SOLIDWORKS Toolbox",
        },
        "routing": {
            "prog_ids": ["Routing.RoutingAddIn", "Routing.Addin"],
            "name": "SOLIDWORKS Routing",
        },
        "motion": {
            "prog_ids": ["SWMotion.SWMotionAddIn", "Motion.Addin"],
            "files": ["cmotionsw.dll"],  # no ProgID on 2025/2026; the add-in DLL is in the install root
            "name": "SOLIDWORKS Motion",
        },
    }

    @staticmethod
    def _progid_registered(prog_id: str) -> bool:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{prog_id}\\CLSID"):
                return True
        except Exception:
            return False

    @classmethod
    def get_system_capabilities(cls, sw_app: Optional[Any] = None) -> Dict[str, Any]:
        """
        Inspect the local system and SolidWorks instance for supported features.
        """
        info = get_solidworks_info()
        sta = get_sta_worker()

        caps: Dict[str, Any] = {
            "installation": {
                "found": info.get("found", False),
                "version": info.get("version"),
                "exe_path": info.get("exe_path"),
                "install_dir": info.get("install_dir"),
                "templates": info.get("templates", {}),
            },
            "runtime": {
                "connected": sw_app is not None,
                "sta_worker_alive": sta.is_alive,
                "sta_thread_id": sta.thread_id,
            },
            "addins": {},
            "active_document": None,
        }

        # Query live COM application if available
        if sw_app is not None:
            try:
                # Query revision number
                try:
                    rev = sw_app.RevisionNumber
                except Exception:
                    rev = sw_app.RevisionNumber()
                caps["runtime"]["revision"] = str(rev)

                # Query document count
                try:
                    raw_count = getattr(sw_app, "GetDocumentCount", None)
                    count_val = raw_count() if callable(raw_count) else raw_count
                    caps["runtime"]["document_count"] = int(count_val) if count_val is not None else 0
                except Exception:
                    pass

                # Active document info
                doc = getattr(sw_app, "ActiveDoc", None)
                if doc is not None:
                    try:
                        title = doc.GetTitle
                        if callable(title):
                            title = title()
                    except Exception:
                        title = "Unknown"

                    try:
                        path = doc.GetPathName
                        if callable(path):
                            path = path()
                    except Exception:
                        path = ""

                    try:
                        doc_type = doc.GetType
                        if callable(doc_type):
                            doc_type = doc_type()
                        type_str = {1: "Part", 2: "Assembly", 3: "Drawing"}.get(doc_type, "Unknown")
                    except Exception:
                        type_str = "Unknown"

                    caps["active_document"] = {
                        "title": title,
                        "path": path,
                        "type": type_str,
                    }

                # Check add-ins
                for addin_key, addin_meta in cls.ADDINS_TO_CHECK.items():
                    registered = [p for p in addin_meta["prog_ids"] if cls._progid_registered(p)]
                    files_found = []
                    if addin_meta.get("files"):
                        try:
                            from ..utils import resolve_solidworks_install_dir
                            root = resolve_solidworks_install_dir(sw_app)
                            files_found = [f for f in addin_meta["files"] if (root / f).exists()]
                        except Exception:
                            files_found = []
                    entry = {
                        "name": addin_meta["name"],
                        "installed": bool(registered) or bool(files_found),
                        "loaded": False,
                    }
                    for prog_id in registered:
                        try:
                            # GetAddInObject returns the add-in object only while it is loaded
                            if sw_app.GetAddInObject(prog_id) is not None:
                                entry["loaded"] = True
                                entry["prog_id"] = prog_id
                                break
                        except Exception:
                            continue
                    if addin_key == "toolbox" and not registered:
                        # Toolbox's COM class is not registered under these ProgIDs on every install;
                        # the DLL next to SLDWORKS.exe is the reliable sign it is installed (MCP-076).
                        try:
                            exe_dir = os.path.dirname(str(sw_app.GetExecutablePath()))
                            dll = os.path.join(exe_dir, "Toolbox", "SwBrowser.dll")
                            if os.path.exists(dll):
                                entry["installed"] = True
                                entry["dll_path"] = dll
                                entry["note"] = ("Loaded state cannot be read through COM for Toolbox; "
                                                 "load_addin {'name': 'toolbox'} reports it (code 2 = already loaded).")
                        except Exception:
                            pass
                    caps["addins"][addin_key] = entry
            except Exception as e:
                caps["runtime"]["inspection_error"] = str(e)

        # Every registered add-in (Visualize, Flow Simulation, Plastics, CAM, ...), by title; each can
        # be loaded with load_addin by (part of) its title. PhotoView 360 was retired in SOLIDWORKS
        # 2024 (renders come from SOLIDWORKS Visualize).
        try:
            caps["registered_addins"] = [
                {"title": a["title"], "file_found": bool(a["dll"]) and os.path.exists(a["dll"])}
                for a in discover_registered_addins()
            ]
        except Exception as e:
            caps["registered_addins_error"] = str(e)

        return caps

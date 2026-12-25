"""
Safe Filesystem Policy
----------------------
Enforces security boundaries, path canonicalization, and extension checks
for all file operations (open, save, export, screenshot).
"""

import os
import tempfile
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Set, Tuple

ALLOWED_DIRS_ENV = "SW_MCP_ALLOWED_DIRS"
TOOLBOX_DIR_ENV = "SW_MCP_TOOLBOX_DIR"


def default_output_dir(sub: str = "") -> str:
    """
    A folder the user can write to and find again: Documents\\SolidCADWorks[\\sub], else the temp
    folder. The server's working directory is wherever the MCP client started it (often
    C:\\Windows\\System32 or the plugin's install folder) and is usually not writable.
    """
    candidates = []
    profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    for docs in (os.path.join(profile, "Documents"), os.path.join(profile, "OneDrive", "Documents")):
        if os.path.isdir(docs):
            candidates.append(os.path.join(docs, "SolidCADWorks"))
    candidates.append(os.path.join(tempfile.gettempdir(), "SolidCADWorks"))
    for base in candidates:
        path = os.path.join(base, sub) if sub else base
        try:
            os.makedirs(path, exist_ok=True)
            return path
        except OSError:
            continue
    return tempfile.gettempdir()


def toolbox_data_dirs() -> List[str]:
    """Toolbox data folders to try, best first: SW_MCP_TOOLBOX_DIR, the location SOLIDWORKS has in the
    registry (newest version first; a second install uses e.g. 'C:\\SOLIDWORKS Data (2)'), the default."""
    out = [p.strip().strip('"') for p in (os.environ.get(TOOLBOX_DIR_ENV) or "").split(os.pathsep)]
    try:
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for year in range(2040, 2017, -1):
                try:
                    with winreg.OpenKey(hive, rf"SOFTWARE\SolidWorks\SOLIDWORKS {year}\General") as key:
                        out.append(str(winreg.QueryValueEx(key, "Toolbox Data Location")[0]))
                except OSError:
                    continue
    except ImportError:
        pass
    out.append(r"C:\SOLIDWORKS Data")
    seen: Set[str] = set()
    return [p for p in (os.path.expandvars(os.path.expanduser(d)).rstrip("\\/") for d in out if d)
            if not (p.lower() in seen or seen.add(p.lower()))]


class FileSystemPolicy:
    """
    Enforces safe filesystem access boundaries for SolidWorks operations.
    Prevents directory traversal, unauthorized disk access, and invalid file types.
    """

    ALLOWED_CAD_EXTENSIONS: Set[str] = {
        ".sldprt",
        ".sldasm",
        ".slddrw",
        ".prtdot",
        ".asmdot",
        ".drwdot",
        ".step",
        ".stp",
        ".iges",
        ".igs",
        ".stl",
        ".x_t",
        ".x_b",
        ".dxf",
        ".dwg",
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
    }

    def __init__(self, allowed_roots: Optional[List[str]] = None):
        roots = allowed_roots or []
        # Include current working directory by default
        roots.append(os.getcwd())
        # Include user profile / Documents / Desktop
        user_profile = os.environ.get("USERPROFILE")
        if user_profile:
            roots.append(user_profile)
        # Include temp folder
        roots.append(tempfile.gettempdir())
        # Include test directory if configured via environment or tempfile
        env_test_dir = os.environ.get("SWMCP_TEST_DIR") or os.environ.get("SWMCP_TESTS_DIR")
        if env_test_dir:
            roots.append(env_test_dir)
        roots.append(os.path.join(tempfile.gettempdir(), "SWMCP_Tests"))
        legacy_test_dir = r"C:\SWMCP_Tests"
        if os.path.exists(legacy_test_dir):
            roots.append(legacy_test_dir)
        # SOLIDWORKS Toolbox data folder (library parts opened and inserted read-only, MCP-076).
        # Registered and default locations plus an override for a custom Toolbox location.
        roots.extend(toolbox_data_dirs())
        # Project folders elsewhere (another drive, a network share): SW_MCP_ALLOWED_DIRS=D:\Work;E:\CAD
        for extra in (os.environ.get(ALLOWED_DIRS_ENV) or "").split(os.pathsep):
            if extra.strip():
                roots.append(os.path.expandvars(os.path.expanduser(extra.strip().strip('"'))))

        # Resolve to canonical paths
        self.allowed_roots: List[str] = [
            os.path.realpath(r).lower() for r in roots if os.path.exists(r)
        ]
        # Folders of the documents open in SolidWorks are allowed too, so a model the user opened
        # from a project folder can be saved and exported next to itself. Set by the automation.
        self.dynamic_roots_provider: Optional[Callable[[], Iterable[str]]] = None

    def _dynamic_roots(self) -> List[str]:
        if self.dynamic_roots_provider is None:
            return []
        try:
            return [os.path.realpath(p).lower() for p in self.dynamic_roots_provider() if p]
        except Exception:
            return []

    @staticmethod
    def normalize(filepath: str) -> str:
        """Expand ~ and %VARS%; a relative path goes into the default output folder rather than the
        server's working directory (which is usually not writable)."""
        p = os.path.expandvars(os.path.expanduser(filepath.strip().strip('"').strip("'")))
        if not os.path.isabs(p):
            p = os.path.join(default_output_dir(), p)
        return p

    def add_allowed_root(self, path: str) -> None:
        """Add an authorized directory root."""
        resolved = os.path.realpath(path).lower()
        if resolved not in self.allowed_roots and os.path.exists(resolved):
            self.allowed_roots.append(resolved)

    def is_path_allowed(self, path: str) -> bool:
        """Verify whether a path lies within authorized directory roots."""
        try:
            canonical = os.path.realpath(path).lower()
            return any(
                canonical == root or canonical.startswith(root + os.sep)
                for root in list(self.allowed_roots) + self._dynamic_roots()
            )
        except Exception:
            return False

    def validate_path(
        self,
        filepath: str,
        must_exist: bool = False,
        allowed_extensions: Optional[Set[str]] = None,
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Validate path safety, extension, and existence.

        Returns:
            Tuple of (is_valid, canonical_path_or_none, error_message_or_none)
        """
        if not filepath or not filepath.strip():
            return False, None, "Filepath cannot be empty."

        clean_path = self.normalize(filepath)

        # Canonicalize path
        try:
            canonical = os.path.realpath(clean_path)
        except Exception as e:
            return False, None, f"Invalid path syntax: {e}"

        # Verify allowed directory root
        if not self.is_path_allowed(canonical):
            return False, None, (
                f"Access denied: path '{filepath}' is outside the folders the server may use (the user "
                f"profile, the temp folder, {default_output_dir()} and the folders of documents open in "
                f"SolidWorks). Use one of those, or have the user add the folder to the {ALLOWED_DIRS_ENV} "
                "environment variable (folders separated by ';') and restart the client.")

        # Extension check
        ext = os.path.splitext(canonical)[1].lower()
        valid_exts = allowed_extensions or self.ALLOWED_CAD_EXTENSIONS
        if valid_exts and ext not in valid_exts:
            return (
                False,
                None,
                f"Unsupported file extension '{ext}'. Permitted extensions: {', '.join(sorted(valid_exts))}",
            )

        # Existence check
        if must_exist and not os.path.isfile(canonical):
            return False, None, f"File does not exist: '{canonical}'"

        return True, canonical, None


# Process-wide singleton
_GLOBAL_FS_POLICY: Optional[FileSystemPolicy] = None


def get_fs_policy() -> FileSystemPolicy:
    """Get or initialize the global FileSystemPolicy singleton."""
    global _GLOBAL_FS_POLICY
    if _GLOBAL_FS_POLICY is None:
        _GLOBAL_FS_POLICY = FileSystemPolicy()
    return _GLOBAL_FS_POLICY

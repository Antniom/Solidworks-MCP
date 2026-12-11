"""Reports filed 5-8 Dec 2026: toolbox_part tuple, open_document error 2, capture folder, measure selection."""
import os

from solidworks_mcp.core.com_compat import (byref_int, com_out, describe_load_errors, folder_write_problem,
                                            open_doc6)


class _Doc:
    Extension = object()


class _LateApp:
    """Late binding: returns the doc and fills the ByRef VARIANT."""
    def __init__(self, err=0):
        self.err = err

    def OpenDoc6(self, path, t, opt, cfg, e, w):
        e.value = self.err
        return _Doc()


class _EarlyApp:
    """Early binding (makepy cache): ignores the VARIANTs and returns (doc, errors, warnings)."""
    def OpenDoc6(self, path, t, opt, cfg, e, w):
        return (_Doc(), 2, 0)


def test_open_doc6_late_binding():
    doc, err, warn = open_doc6(_LateApp(err=0), "x.SLDPRT", 1)
    assert isinstance(doc, _Doc) and err == 0 and warn == 0


def test_open_doc6_early_binding_tuple():
    doc, err, warn = open_doc6(_EarlyApp(), "x.SLDPRT", 1)
    assert isinstance(doc, _Doc), "the tuple must be unwrapped (toolbox_part: 'tuple' has no attribute 'Extension')"
    assert err == 2 and warn == 0


def test_com_out_plain_and_tuple():
    e = byref_int(0)
    assert com_out(True, e) == (True, [0])
    assert com_out((False, 64), e) == (False, [64])


def test_describe_load_errors():
    assert "not found" in describe_load_errors(2)
    assert "same name" in describe_load_errors(65536)
    assert describe_load_errors(0) == "error 0"


def test_folder_write_problem(tmp_path):
    assert folder_write_problem(str(tmp_path)) is None
    missing = os.path.join(str(tmp_path), "v5")
    msg = folder_write_problem(missing)
    assert msg and "does not exist" in msg and "not writable" not in msg
    assert not os.listdir(str(tmp_path)), "the write probe must clean up after itself"


def test_file_load_errors_match_swconst_tlb():
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    from test_constants_tlb import get_tlb_enums  # skips when swconst.tlb is not installed
    from solidworks_mcp.core.com_compat import FILE_LOAD_ERRORS
    tlb = get_tlb_enums()["swFileLoadError_e"]
    assert set(FILE_LOAD_ERRORS) == set(tlb.values())

"""MCP-052 (mate turns an already-mated component over) and MCP-066 (embedded STEP child-name collision)."""
from solidworks_mcp.automation.assemblies import AssemblyOperations
from solidworks_mcp.automation.documents import DocumentOperations

I = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def test_flipped_axes_detects_half_turn_about_x():
    half_x = [[1, 0, 0], [0, -1, 0], [0, 0, -1]]
    assert AssemblyOperations._flipped_axes(I, half_x) == ["Y", "Z"]


def test_flipped_axes_ignores_quarter_turn_and_identity():
    quarter_y = [[0, 0, -1], [0, 1, 0], [1, 0, 0]]
    assert AssemblyOperations._flipped_axes(I, quarter_y) == []
    assert AssemblyOperations._flipped_axes(I, I) == []


def test_embedded_child_path():
    f = DocumentOperations._is_embedded_child_path
    assert f(r"C:\Users\x\AppData\Local\Temp\swx34568\IC~~\Board.step.SLDPRT")
    assert f(r"C:\work\Board^Parent.sldprt")
    assert not f(r"C:\SOLIDWORKS Data\browser\ISO\bolts\ISO 4017.sldprt")


def test_collision_warning_text():
    assert DocumentOperations._collision_warning([]) == ""
    w = DocumentOperations._collision_warning([{"component": "A-1/Board.step-1", "file": r"C:\t\IC~~\Board.step.SLDPRT"}])
    assert "child-name collision" in w and "Board.step.SLDPRT" in w

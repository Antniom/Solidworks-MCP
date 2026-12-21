"""Sustainability tool: the parts that need no SolidWorks (report parsing, input checks, schema)."""
import os

import pytest

from solidworks_mcp import server
from solidworks_mcp.automation import sustainability as s

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "sustainability_report.csv")
CURRENT = {"material_name": "ABS", "material_class": "Plastics"}


class FakeDB:
    classes = {"Plastics": {"ABS": {"processes": {"injection_mold": {}, "extrusion": {}}}}}

    def find(self, name, cls=None):
        return [("Plastics", "ABS", self.classes["Plastics"]["ABS"])] if name.lower() == "abs" and cls in (None, "Plastics") else []


@pytest.fixture
def tool(monkeypatch):
    monkeypatch.setattr(s, "find_materials_db", lambda *_: FakeDB())
    return s.SustainabilityOperations()


def test_csv_report_is_read_by_label():
    rep = s.parse_csv_report(open(FIXTURE, encoding="utf-8").read())
    carbon = rep["impacts"]["carbon_footprint"]
    assert carbon["unit"] == "kg CO2"
    assert (carbon["material"], carbon["manufacturing"], carbon["use"], carbon["end_of_life"], carbon["transportation"]) == (
        0.811774, 0.0386657, 0, 0.0635278, 0.00607325)
    assert carbon["total"] == 0.920041
    assert rep["impacts"]["water_eutrophication"]["manufacturing"] == 9.40824e-06
    assert rep["model"].endswith("lca_test_block.SLDPRT")
    assert rep["inputs"]["Part Weight"] == {"value": 160.8, "unit": "g"}
    assert rep["inputs"]["Truck Transportation"]["unit"] == "km"


def test_checks_reject_what_solidworks_accepts_silently(tool):
    for bad in ({"process": "nonsense"}, {"process": "milled"}, {"material_name": "No Such"},
                {"end_of_life_pct": {"recycled": 50}}, {"material_class": "Plastics"}):
        with pytest.raises(s.SustainabilityError):
            tool._sust_check_inputs(bad, CURRENT, [])


def test_checks_resolve_names_and_fill_groups(tool):
    notes = []
    out = tool._sust_check_inputs({"material_name": "abs", "process": "Injection Molded", "transport_km": {},
                                   "end_of_life_pct": {"recycled": 25, "landfill": 75}}, CURRENT, notes)
    assert (out["material_class"], out["material_name"], out["process"]) == ("Plastics", "ABS", "injection_mold")
    assert out["end_of_life_pct"]["incinerated"] == 0 and out["transport_km"]["truck"] == 0.001 and notes


def test_refused_values_are_found():
    diff = s.SustainabilityOperations._sust_differences
    assert diff({"recycled_content_pct": 30, "paint": "none"}, {"recycled_content_pct": 0.0, "paint": "none"}) == {
        "recycled_content_pct": {"asked": 30, "is": 0.0}}
    assert diff({"material_name": "356.0-T6 Cast"}, {"material_name": "356.0-T6 Cast (SS)"}) == {}


def test_schema():
    v = server._validate_tool_arguments
    assert v("sustainability", {"action": "set_inputs", "inputs": {"material_name": "ABS", "transport_km": {"truck": 500}}}) is None
    assert v("sustainability", {"action": "set_inputs", "inputs": {"truck": 500}}) is not None
    assert v("sustainability", {"action": "delete"}) is not None


def test_long_material_names_are_expanded(tmp_path):
    full = "356.0-T6 Permanent Mold cast (SS)"
    dat = tmp_path / "materials process.dat"
    dat.write_text('<G><Grouping Alias="Material specific settings"><Grouping Alias="Aluminium Alloys">'
                   f'<Grouping Alias="{s.short_name(full)}"><Parameter Alias="die_cast"><Value Amount="0"/></Parameter>'
                   '<Grouping Alias="die_cast_mfg_params"><Parameter Alias="electricity"><Value Amount="1.85"/></Parameter>'
                   '</Grouping></Grouping></Grouping></Grouping></G>', encoding="utf-8")
    hits = s.MaterialsDB(str(dat), [full]).find("356.0-T6 Permanent Mold cast")
    assert [(h[0], h[1]) for h in hits] == [("Aluminium Alloys", full)]
    assert hits[0][2]["processes"]["die_cast"]["electricity_kwh_per_kg"] == 1.85

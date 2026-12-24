import os
import sys

import ezdxf
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from extractors.cad_extractor import CADExtractor  # noqa: E402


@pytest.fixture
def sheet(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    block = doc.blocks.new("TB")
    block.add_text("STATIC TITLE", dxfattribs={"insert": (80, 10)})
    block.add_attdef("DWG_NO", (80, 5))
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 70), (0, 70)], close=True)
    msp.add_blockref("TB", (0, 0)).add_auto_attribs({"DWG_NO": "A-101"})
    msp.add_text("body note", dxfattribs={"insert": (10, 60)})
    path = str(tmp_path / "sheet.dxf")
    doc.saveas(path)
    return path


def test_reads_block_text_and_attributes(sheet):
    texts = {e["text"] for e in CADExtractor(sheet).extracted_text_entities}
    assert texts == {"STATIC TITLE", "A-101", "body note"}


def test_bounds_follow_geometry(sheet):
    assert CADExtractor(sheet).bbox == pytest.approx((0, 0, 100, 70), abs=1)


def test_grid_rule_reads_title_block_corner(sheet):
    rules = {
        "extraction_mode": "xy_grid_only",
        "grid_rules": [{"field": "Drawing Number", "x_min_pct": 70, "y_min_pct": 90,
                        "x_max_pct": 100, "y_max_pct": 100}],
    }
    assert CADExtractor(sheet).extract_with_rules(rules)["Drawing Number"] == "A-101"

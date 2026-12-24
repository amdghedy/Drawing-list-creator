import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import register_logic as logic  # noqa: E402


def rec(number, rev, name="a.pdf"):
    return {"Drawing Number": number, "Revision": rev, "Drawing Title": "T", "File Name": name}


def test_flags_superseded_and_unclear():
    rows = [rec("A1", "A"), rec("A1", "B"), rec("A2", "A"), rec("A2", "1"),
            rec("A3", "A"), rec("A3", "A", "a.dwg")]
    logic.check(rows)
    assert [r["Issues"] for r in rows] == [
        "Superseded", "", "Revision order unclear", "Revision order unclear", "", ""]


def test_compare():
    assert logic.compare([rec("A1", "P2")], [rec("A1", "P10"), rec("B1", "A")]) == [
        "ADDED    B1 rev A", "CHANGED  A1: P2 -> P10"]


def test_rename_never_collides(tmp_path):
    rows = [{**rec("A1", "A"), "File Path": str(tmp_path / n)} for n in ("x.pdf", "y.pdf")]
    assert len(logic.plan_renames(rows, "{number}_{rev}")) == 1

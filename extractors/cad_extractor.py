import os
import re
from typing import Any, Dict, List, Optional, Tuple

import ezdxf
import ezdxf.bbox

from extractors.dwg_reader import load_cad_document

SCALE_PATTERNS = (
    r'(?i)\bscale\s*[:=\-]?\s*([1-9]\d*:[1-9]\d*|1/\d+"?\s*=\s*1\'-0"?|NTS|N\.T\.S\.|AS\s+SHOWN|AS\s+NOTED)\b',
    r'\b(1:[1-9]\d{0,3})\b',
    r'\b(1/[24816]"\s*=\s*1\'-0")\b',
    r'(?i)\b(NTS|N\.T\.S\.|AS\s+SHOWN|AS\s+NOTED)\b',
)


def format_assembled_drawing_number(
    words: List[str], delimiter: str = "-", exclude_revision: bool = True
) -> Tuple[str, str]:
    """Assemble multi-cell title block words into a Drawing Number and optional trailing Revision."""
    cleaned = [w.strip() for w in words if w and w.strip()]
    if not cleaned:
        return "", ""

    rev = ""
    if exclude_revision and len(cleaned) >= 2:
        last = cleaned[-1]
        if re.match(r"^[A-Z0-9]{1,2}$", last) and not re.match(r"^\d{2,}$", last):
            rev = last
            cleaned = cleaned[:-1]

    joined = delimiter.join(cleaned)
    return joined, rev


def parse_dwg_binary_strings(file_path: str) -> Dict[str, Any]:
    """Fallback binary string scanner for .dwg files if CAD engines cannot parse them."""
    result: Dict[str, Any] = {
        "Drawing Number": "",
        "Drawing Title": "",
        "Revision": "",
        "Scale": "",
        "Date": "",
        "Author": "",
    }
    try:
        with open(file_path, "rb") as f:
            raw = f.read()
        ascii_strings = re.findall(rb"[\x20-\x7E]{3,}", raw)
        decoded = [s.decode("ascii", errors="ignore").strip() for s in ascii_strings]
        joined_text = "\n".join(decoded)

        for pat in SCALE_PATTERNS:
            m = re.search(pat, joined_text)
            if m:
                result["Scale"] = m.group(1) if m.groups() else m.group(0)
                break

        base = os.path.splitext(os.path.basename(file_path))[0]
        m_num = re.search(r"([A-Z0-9]{2,6}[-_\s]?[0-9]{2,5})", base, re.IGNORECASE)
        if m_num:
            result["Drawing Number"] = m_num.group(1).upper()
    except Exception as exc:
        print(f"DWG binary fallback error: {exc}")
    return result


class CADExtractor:
    def __init__(self, file_path: str, space: str = "auto"):
        self.file_path = file_path
        self.space = space
        self.doc: Optional[ezdxf.document.Drawing] = None
        self.extracted_text_entities: List[Dict[str, Any]] = []
        self.block_attribs: List[Dict[str, str]] = []
        self.bbox: Tuple[float, float, float, float] = (0.0, 0.0, 100.0, 100.0)
        self.is_binary_dwg: bool = False
        self.dwg_fallback_data: Dict[str, Any] = {}
        self.engine_used: str = ""
        self.load_error: Optional[str] = None
        self._load_file()

    def _load_file(self) -> None:
        ext = os.path.splitext(self.file_path)[1].lower()
        doc, engine, err = load_cad_document(self.file_path)
        self.engine_used = engine
        self.load_error = err

        if doc is not None:
            self.doc = doc
            self._parse_entities(self.space)
            return

        if ext == ".dwg":
            self.is_binary_dwg = True
            self.dwg_fallback_data = parse_dwg_binary_strings(self.file_path)

    def _parse_entities(self, space: str = "auto") -> None:
        if not self.doc:
            return
        self.extracted_text_entities = []
        self.block_attribs = []
        self.bbox = (0.0, 0.0, 100.0, 100.0)

        def add_text(ent: Any) -> None:
            dxftype = ent.dxftype()
            if dxftype == "MTEXT":
                text = " ".join(ent.plain_text().split())
                point = ent.dxf.insert
            elif dxftype in ("TEXT", "ATTRIB"):
                text = ent.plain_text().strip()
                point = ent.get_placement()[1]
            else:
                return
            if text:
                self.extracted_text_entities.append(
                    {"text": text, "layer": ent.dxf.layer,
                     "x": float(point[0]), "y": float(point[1])}
                )

        def walk(entities: Any, depth: int = 0) -> None:
            for ent in entities:
                try:
                    if ent.dxftype() != "INSERT":
                        add_text(ent)
                        continue
                    for attrib in ent.attribs:
                        tag = attrib.dxf.tag.upper().strip()
                        val = attrib.dxf.text.strip()
                        if tag and val:
                            self.block_attribs.append(
                                {"block_name": ent.dxf.name, "tag": tag, "value": val}
                            )
                        if not attrib.is_invisible:
                            add_text(attrib)
                    # Title block text usually lives inside (nested) blocks.
                    if depth < 8:
                        walk(
                            (v for v in ent.virtual_entities() if v.dxftype() != "ATTDEF"),
                            depth + 1,
                        )
                except Exception as exc:  # one bad entity must not lose the sheet
                    print(f"Skipped CAD entity: {exc}")

        layout = self.resolve_layout(space)
        walk(layout)

        # Grid percentages are relative to the drawn sheet, not only to its text.
        extents = ezdxf.bbox.extents(layout, fast=True)
        if extents.has_data:
            min_x, min_y = extents.extmin.x, extents.extmin.y
            max_x, max_y = extents.extmax.x, extents.extmax.y
            self.bbox = (
                min_x,
                min_y,
                max_x if max_x > min_x else min_x + 100.0,
                max_y if max_y > min_y else min_y + 100.0,
            )

    def resolve_layout(self, space: str = "auto") -> Any:
        """Return the single layout to read, so two coordinate systems never mix."""
        if space.startswith("layout:"):
            name = space.split(":", 1)[1]
            if name in self.doc.layouts:
                return self.doc.layouts.get(name)
        if space in ("auto", "paper"):
            sheet = self.doc.paperspace()
            if space == "paper" or len(sheet.query("TEXT MTEXT INSERT")):
                return sheet
        return self.doc.modelspace()

    def extract_with_rules(self, rules_config: Dict[str, Any]) -> Dict[str, Any]:
        file_name = os.path.basename(self.file_path)
        ext = os.path.splitext(file_name)[1].upper().replace(".", "")
        res: Dict[str, Any] = {
            "Drawing Number": "",
            "Drawing Title": "",
            "Revision": "",
            "Scale": "",
            "Date": "",
            "Author": "",
            "File Name": file_name,
            "File Path": self.file_path,
            "File Type": ext,
            "Status": "Pending",
        }

        mode = rules_config.get("extraction_mode", "combined")

        if self.doc is None:
            if self.is_binary_dwg and self.dwg_fallback_data:
                res.update({k: v for k, v in self.dwg_fallback_data.items() if v})
                res["Status"] = "Partial (DWG Binary Fallback)"
                return res
            res["Status"] = "Error reading CAD file"
            return res

        min_x, min_y, max_x, max_y = self.bbox
        width = max_x - min_x or 1.0
        height = max_y - min_y or 1.0

        def apply_grid_rules() -> int:
            hits = 0
            for rule in rules_config.get("grid_rules", []):
                field = rule.get("field", "")
                if not field:
                    continue
                x1_pct = float(rule.get("x_min_pct", 0.0))
                y1_pct = float(rule.get("y_min_pct", 0.0))
                x2_pct = float(rule.get("x_max_pct", 100.0))
                y2_pct = float(rule.get("y_max_pct", 100.0))
                delim = rule.get("delimiter", "-")
                excl_rev = bool(rule.get("exclude_revision", True))

                # Convert top-down UI Y% to bottom-up CAD Y coordinates
                cad_x1 = min_x + (x1_pct / 100.0) * width
                cad_x2 = min_x + (x2_pct / 100.0) * width
                cad_y_top = max_y - (y1_pct / 100.0) * height
                cad_y_bot = max_y - (y2_pct / 100.0) * height

                matched = [
                    e
                    for e in self.extracted_text_entities
                    if cad_x1 <= e["x"] <= cad_x2 and cad_y_bot <= e["y"] <= cad_y_top
                ]
                matched.sort(key=lambda it: (-round(it["y"], 1), it["x"]))
                words = [it["text"] for it in matched]
                if not words:
                    continue

                if field == "Drawing Number":
                    dwg_no, rev = format_assembled_drawing_number(
                        words, delimiter=delim, exclude_revision=excl_rev
                    )
                    if dwg_no:
                        res["Drawing Number"] = dwg_no
                        hits += 1
                    if rev and not res.get("Revision"):
                        res["Revision"] = rev
                else:
                    res[field] = " ".join(words)
                    hits += 1
            return hits

        def apply_cad_rules() -> int:
            hits = 0
            for rule in rules_config.get("cad_rules", []):
                field = rule.get("field", "")
                if not field or res.get(field):
                    continue
                rtype = rule.get("rule_type", "")
                if rtype == "block_attribute":
                    bname = (rule.get("block_name") or "*").upper()
                    tname = (rule.get("tag_name") or "").upper()
                    for attr in self.block_attribs:
                        if (bname == "*" or bname in attr["block_name"].upper()) and (
                            tname == attr["tag"] or tname in attr["tag"]
                        ):
                            res[field] = attr["value"]
                            hits += 1
                            break
                elif rtype == "layer_name":
                    lname = (rule.get("layer_name") or "").lower()
                    vals = [
                        e["text"]
                        for e in self.extracted_text_entities
                        if e["layer"].lower() == lname
                    ]
                    if vals:
                        res[field] = " ".join(vals)
                        hits += 1
            return hits

        def apply_regex_rules() -> int:
            hits = 0
            full_text = "\n".join(e["text"] for e in self.extracted_text_entities)
            for rule in rules_config.get("regex_rules", []):
                field = rule.get("field", "")
                pat = rule.get("pattern", "")
                if not field or not pat or res.get(field):
                    continue
                try:
                    m = re.search(pat, full_text, re.IGNORECASE)
                    if m:
                        res[field] = m.group(1) if m.groups() else m.group(0)
                        hits += 1
                except re.error:
                    pass
            return hits

        if mode == "xy_grid_only":
            hits = apply_grid_rules()
            res["Status"] = "OK (X-Y Grid Mode)" if hits else "Partial Extraction"
            return res

        if mode == "cad_block_only":
            hits = apply_cad_rules()
            res["Status"] = "OK (CAD Block Mode)" if hits else "Partial Extraction"
            return res

        if mode == "layer_only":
            hits = 0
            for rule in rules_config.get("cad_rules", []):
                if rule.get("rule_type") == "layer_name":
                    field = rule.get("field", "")
                    lname = (rule.get("layer_name") or "").lower()
                    vals = [
                        e["text"]
                        for e in self.extracted_text_entities
                        if e["layer"].lower() == lname
                    ]
                    if field and vals:
                        res[field] = " ".join(vals)
                        hits += 1
            res["Status"] = "OK (Layer Mode)" if hits else "Partial Extraction"
            return res

        if mode == "regex_only":
            hits = apply_regex_rules()
            res["Status"] = "OK (Regex Mode)" if hits else "Partial Extraction"
            return res

        # Smart Combined (Auto Fallback)
        apply_grid_rules()
        apply_cad_rules()
        apply_regex_rules()

        if not res["Drawing Number"]:
            for attr in self.block_attribs:
                if attr["tag"] in ("DWG_NO", "DRAWING_NO", "DWG_NUM"):
                    res["Drawing Number"] = attr["value"]
                    break
        if not res["Drawing Title"]:
            for attr in self.block_attribs:
                if attr["tag"] in ("TITLE", "DRAWING_TITLE", "TITLE1"):
                    res["Drawing Title"] = attr["value"]
                    break
        if not res["Drawing Number"]:
            base = os.path.splitext(file_name)[0]
            m = re.search(r"([A-Z0-9]{2,6}[-\s]?[0-9]{3,5})", base, re.IGNORECASE)
            if m:
                res["Drawing Number"] = m.group(1).upper()

        engine_tag = f" [{self.engine_used}]" if self.engine_used == "libredwg" else ""
        res["Status"] = f"OK (Combined Mode){engine_tag}" if (res["Drawing Number"] or res["Drawing Title"]) else "Partial Extraction"
        return res

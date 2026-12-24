"""Register checks, revision comparison and safe renaming (no GUI dependencies)."""
import os
import re
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

Record = Dict[str, str]
REQUIRED = ("Drawing Number", "Drawing Title", "Revision")


def _number(rec: Record) -> str:
    return str(rec.get("Drawing Number", "")).strip().upper()


def _rev(rec: Record) -> str:
    return str(rec.get("Revision", "")).strip().upper()


def revision_key(rev: str) -> Tuple:
    return tuple(int(p) if p.isdigit() else p for p in re.findall(r"\d+|[A-Z]+", rev.upper()))


def newer(a: str, b: str) -> Optional[bool]:
    """True if a is newer than b; None when the two schemes cannot be ordered (A vs 1)."""
    ka, kb = revision_key(a), revision_key(b)
    if not a or not b:
        return bool(a)
    if any(type(x) is not type(y) for x, y in zip(ka, kb)):
        return None
    return (len(a), ka) > (len(b), kb) if a.isalpha() and b.isalpha() else ka > kb


def check(records: List[Record]) -> None:
    """Fill the 'Issues' field: missing values, duplicates, superseded or unclear revisions."""
    groups = defaultdict(list)
    for rec in records:
        missing = [f for f in REQUIRED if not str(rec.get(f, "")).strip()]
        rec["Issues"] = "Missing " + ", ".join(missing) if missing else ""
        if _number(rec):
            # A PDF and a CAD file of one drawing are a pair, not duplicates.
            kind = os.path.splitext(rec.get("File Name", ""))[1].lower()
            groups[(_number(rec), kind)].append(rec)
    for group in groups.values():
        if len(group) < 2:
            continue
        for rec in group:
            others = [o for o in group if o is not rec]
            if any(_rev(o) == _rev(rec) for o in others):
                note = "Duplicate number and revision"
            elif any(newer(_rev(o), _rev(rec)) is None for o in others):
                note = "Revision order unclear"
            elif any(newer(_rev(o), _rev(rec)) for o in others):
                note = "Superseded"
            else:
                continue
            rec["Issues"] = "; ".join(filter(None, [rec["Issues"], note]))


def compare(old: List[Record], new: List[Record]) -> List[str]:
    def latest(records):
        out = {}
        for r in records:
            n = _number(r)
            if n and (n not in out or newer(_rev(r), out[n])):
                out[n] = _rev(r)
        return out

    a, b = latest(old), latest(new)
    lines = [f"ADDED    {n} rev {b[n] or '-'}" for n in sorted(b.keys() - a.keys())]
    lines += [f"REMOVED  {n}" for n in sorted(a.keys() - b.keys())]
    lines += [f"CHANGED  {n}: {a[n] or '-'} -> {b[n] or '-'}"
              for n in sorted(a.keys() & b.keys()) if a[n] != b[n]]
    return lines


def plan_renames(records: List[Record], template: str) -> List[Tuple[str, str]]:
    """Return (old_path, new_path) pairs; never overwrites and skips unnamed drawings."""
    plan, taken = [], set()
    for rec in records:
        src = rec.get("File Path", "")
        if not src or not _number(rec):
            continue
        name = template.format(number=_number(rec), rev=_rev(rec) or "-",
                               title=str(rec.get("Drawing Title", "")).strip())
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .")[:180]
        dst = os.path.join(os.path.dirname(src), name + os.path.splitext(src)[1])
        if dst == src or dst.lower() in taken or os.path.exists(dst):
            continue
        taken.add(dst.lower())
        plan.append((src, dst))
    return plan

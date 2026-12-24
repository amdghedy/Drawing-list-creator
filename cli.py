"""Batch register builder.  Example: python cli.py DRAWINGS_FOLDER -o register.xlsx"""
import argparse
import csv
import json
import os
import sys

import register_logic as logic
from config_manager import ConfigManager
from exporters.excel_exporter import ExcelExporter
from extractors.unified_extractor import UnifiedExtractor

COLUMNS = ["Drawing Number", "Drawing Title", "Revision", "Scale", "Date", "Author",
           "File Name", "File Path", "File Type", "Status", "Issues"]


def find_files(folder, types, recursive):
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(files):
            if os.path.splitext(name)[1].lower().lstrip(".") in types:
                yield os.path.abspath(os.path.join(root, name))
        if not recursive:
            break


def safe_cell(value):
    text = str(value or "")
    # Stop drawing text from being run as a spreadsheet formula.
    return "'" + text if text.startswith(("=", "+", "@")) else text


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write(records, path, project):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            out = csv.DictWriter(f, COLUMNS, extrasaction="ignore")
            out.writeheader()
            out.writerows({c: safe_cell(r.get(c)) for c in COLUMNS} for r in records)
    elif ext == ".json":
        with open(path, "w", encoding="utf-8") as f:
            json.dump(records, f, indent=2, ensure_ascii=False)
    elif ext == ".xlsx":
        # The Excel exporter has no Issues column, so show issues under Status.
        rows = [{**{k: safe_cell(v) for k, v in r.items()},
                 "Status": r["Issues"] or r.get("Status", "")} for r in records]
        if not ExcelExporter.export_to_excel(rows, path, project):
            raise SystemExit(f"Could not write {path}")
    else:
        raise SystemExit("Output must end in .xlsx, .csv or .json")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder")
    p.add_argument("-o", "--output", action="append", help="repeatable: .xlsx .csv .json")
    p.add_argument("-r", "--recursive", action="store_true")
    p.add_argument("--types", default="pdf,dwg,dxf")
    p.add_argument("--config", help="rules file (default: the one the app saves)")
    p.add_argument("--project", default="Master Drawings Register")
    p.add_argument("--compare", metavar="OLD.csv", help="report changes since an earlier CSV")
    p.add_argument("--rename", metavar="TEMPLATE", help='e.g. "{number}_{rev}_{title}"')
    p.add_argument("--apply", action="store_true", help="really rename (default: preview)")
    args = p.parse_args(argv)

    if not os.path.isdir(args.folder):
        p.error(f"not a folder: {args.folder}")
    old = read_csv(args.compare) if args.compare else None
    types = {t.strip().lower().lstrip(".") for t in args.types.split(",")}
    files = list(find_files(args.folder, types, args.recursive))
    if not files:
        print("No matching drawings found.")
        return 1

    extractor = UnifiedExtractor(ConfigManager(args.config).config)
    records = []
    for i, path in enumerate(files, 1):
        print(f"[{i}/{len(files)}] {os.path.basename(path)}")
        records.append(extractor.process_file(path))
    logic.check(records)

    if args.rename:
        for src, dst in logic.plan_renames(records, args.rename):
            print(f"{'RENAME' if args.apply else 'WOULD RENAME'} "
                  f"{os.path.basename(src)} -> {os.path.basename(dst)}")
            if args.apply:
                os.rename(src, dst)
                for rec in records:
                    if rec.get("File Path") == src:
                        rec.update({"File Path": dst, "File Name": os.path.basename(dst)})
    if old is not None:
        print("\n".join(logic.compare(old, records)) or "No changes since the old register.")
    for path in args.output or ["drawing_register.xlsx"]:
        write(records, path, args.project)
        print(f"Saved {path}")
    flagged = sum(bool(r["Issues"]) for r in records)
    print(f"{len(records)} drawings, {flagged} with issues.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

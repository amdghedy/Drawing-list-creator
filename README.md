# Drawing-list-creator

CAD & PDF Drawing Metadata Extractor — desktop application for extracting drawing metadata from CAD files (`.dwg` / `.dxf`) and PDF drawings, reviewing the extracted values in a visual grid picker, and exporting the results to Excel.

## Features

- Extracts metadata such as drawing number, title, revision, scale, date and author from CAD and PDF drawing title blocks.
- Uses `ezdxf` for DXF/DWG processing and a bundled GNU LibreDWG `dwg2dxf` converter under `tools/libredwg` for binary DWG files.
- Extracts text from PDF drawings with `pdfplumber` / `pypdf` and supports visual region selection with a PDF/CAD preview.
- Provides a PySide6 GUI for file mapping, preview selection, configuration and Excel export.
- Exports extracted records to formatted Excel workbooks using `openpyxl`.

## Requirements

- Windows (the bundled LibreDWG binaries target Windows).
- Python 3.13, 64-bit. Some modules in this source snapshot are shipped as CPython 3.13 `.pyc` files compiled alongside the available `.py` sources.
- Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

## Run from source

From the project folder:

```powershell
python app.py
```

## Build the Windows executable

The PyInstaller specification is included:

```powershell
python -m pip install pyinstaller
pyinstaller "CAD PDF Drawing Metadata Extractor Tool.spec"
```

The build output is written to `dist/`. `build/` and `dist/` are excluded from this repository because they contain large generated artifacts; the specification and bundled `tools/libredwg` files required for a rebuild are included.

## Project structure

| Path | Purpose |
|---|---|
| `app.py` | GUI entry point. |
| `ui/` | Main window, mapping dialog and visual grid picker. |
| `extractors/` | PDF, CAD, DWG and unified extraction modules. |
| `exporters/` | Excel export module. |
| `config_manager.pyc` | Configuration persistence module. |
| `tools/libredwg/` | Bundled LibreDWG `dwg2dxf` executable and required DLLs. |
| `CAD PDF Drawing Metadata Extractor Tool.spec` | PyInstaller build specification. |
| `requirements.txt` | Python dependencies. |

## Batch command line

```powershell
python cli.py "D:\Drawings" -r -o register.xlsx -o register.csv
python cli.py "D:\Drawings" --compare register.csv -o new_register.csv
python cli.py "D:\Drawings" --rename "{number}_{rev}_{title}"          # preview
python cli.py "D:\Drawings" --rename "{number}_{rev}_{title}" --apply  # rename
```

Extraction uses the rules saved by the desktop app (`--config` selects another file). Requires Python 3.13.

"""
LibreDWG-based DWG Reader Engine for CAD & PDF Drawing Metadata Extractor.
Converts binary .dwg files to .dxf using bundled GNU LibreDWG (dwg2dxf.exe)
with caching, ezdxf.recover fallback, and optional AutoCAD accoreconsole fallback.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Optional, Tuple

import ezdxf
import ezdxf.recover


_CACHE_DIR = os.path.join(tempfile.gettempdir(), "cad_extractor_dwg_cache")


def _find_dwg2dxf() -> Optional[str]:
    """Locate dwg2dxf.exe in frozen bundle, project tools/, or PATH."""
    candidates = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(os.path.join(sys._MEIPASS, "tools", "libredwg", "dwg2dxf.exe"))
        candidates.append(os.path.join(os.path.dirname(sys.executable), "tools", "libredwg", "dwg2dxf.exe"))

    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.path.join(here, "tools", "libredwg", "dwg2dxf.exe"))

    for path in candidates:
        if path and os.path.isfile(path):
            return path

    return shutil.which("dwg2dxf")


def _cache_key(dwg_path: str, suffix: str) -> str:
    st = os.stat(dwg_path)
    raw = f"{os.path.abspath(dwg_path)}|{st.st_mtime_ns}|{st.st_size}|{suffix}"
    digest = hashlib.sha256(raw.encode("utf-8", errors="ignore")).hexdigest()[:20]
    os.makedirs(_CACHE_DIR, exist_ok=True)
    return os.path.join(_CACHE_DIR, f"{digest}_{suffix}.dxf")


def _sanitize_dxf_newlines(src_dxf: str, dst_dxf: str) -> bool:
    """Repair unescaped newlines inside DXF string values emitted by LibreDWG."""
    try:
        out_lines = []
        expect_code = True
        with open(src_dxf, "r", encoding="utf-8", errors="ignore") as f:
            for raw_line in f:
                line = raw_line.rstrip("\r\n")
                stripped = line.strip()
                if expect_code:
                    is_int = bool(stripped) and (
                        stripped.isdigit()
                        or (stripped[0] in "+-" and stripped[1:].isdigit())
                    )
                    if is_int:
                        out_lines.append(line)
                        expect_code = False
                    else:
                        # Continuation of previous string value due to embedded newline
                        if out_lines:
                            out_lines[-1] = out_lines[-1] + " " + stripped
                        # Stay in expect_code = True until the next real group code
                else:
                    out_lines.append(line)
                    expect_code = True

        with open(dst_dxf, "w", encoding="utf-8", newline="\n") as out:
            out.write("\n".join(out_lines) + "\n")
        return True
    except Exception:
        return False


def _read_dxf_with_recover(dxf_path: str) -> Tuple[Optional[ezdxf.document.Drawing], Optional[str]]:
    """Read a DXF file with ezdxf.readfile, falling back to ezdxf.recover.readfile and newline sanitization."""
    try:
        return ezdxf.readfile(dxf_path), None
    except Exception as e_strict:
        try:
            doc, _auditor = ezdxf.recover.readfile(dxf_path)
            return doc, None
        except Exception as e_rec:
            sanitized = dxf_path + ".clean.dxf"
            if _sanitize_dxf_newlines(dxf_path, sanitized):
                try:
                    doc, _auditor = ezdxf.recover.readfile(sanitized)
                    return doc, None
                except Exception as e_clean:
                    return None, f"{e_strict} | recover: {e_rec} | sanitized: {e_clean}"
            return None, f"{e_strict} | recover: {e_rec}"


def _run_dwg2dxf(dwg2dxf_exe: str, dwg_path: str, out_dxf: str, minimal: bool = False) -> Tuple[bool, str]:
    """Run LibreDWG dwg2dxf.exe silently without flashing a console window."""
    if os.path.isfile(out_dxf) and os.path.getsize(out_dxf) > 0:
        return True, ""

    cmd = [dwg2dxf_exe]
    if minimal:
        cmd.append("-m")
    # Convert to a temporary name so a crash or timeout never poisons the cache.
    part = out_dxf + ".part.dxf"
    cmd.extend(["-y", "-o", part, dwg_path])

    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NO_WINDOW

    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=90,
            creationflags=creationflags,
        )
        if proc.returncode >= 0 and os.path.isfile(part) and os.path.getsize(part) > 0:
            os.replace(part, out_dxf)
            return True, ""
        err = (proc.stderr or proc.stdout or b"").decode("utf-8", errors="ignore").strip()
        return False, err or f"dwg2dxf exited with code {proc.returncode}"
    except Exception as exc:
        return False, str(exc)
    finally:
        if os.path.isfile(part):
            os.remove(part)


def load_cad_document(file_path: str) -> Tuple[Optional[ezdxf.document.Drawing], str, Optional[str]]:
    """
    Load a .dxf or .dwg file into an ezdxf Drawing document.
    Returns (doc, engine_used, error_message).
    """
    if not file_path or not os.path.isfile(file_path):
        return None, "none", f"File not found: {file_path}"

    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".dxf":
        doc, err = _read_dxf_with_recover(file_path)
        if doc is not None:
            return doc, "ezdxf", None
        return None, "ezdxf", err

    if ext == ".dwg":
        errors = []

        # 1. LibreDWG (dwg2dxf.exe) - full conversion, then minimal (-m) fallback
        dwg2dxf_exe = _find_dwg2dxf()
        if dwg2dxf_exe:
            for minimal, label in ((False, "libredwg"), (True, "libredwg-minimal")):
                out_dxf = _cache_key(file_path, "min" if minimal else "full")
                ok, conv_err = _run_dwg2dxf(dwg2dxf_exe, file_path, out_dxf, minimal=minimal)
                if ok:
                    doc, read_err = _read_dxf_with_recover(out_dxf)
                    if doc is not None:
                        return doc, label, None
                    errors.append(f"{label}: {read_err}")
                else:
                    errors.append(f"{label}: {conv_err}")
        else:
            errors.append("libredwg: dwg2dxf.exe not found")

        # 2. ODA File Converter (if installed)
        try:
            from ezdxf.addons import odafc
            if odafc.is_installed():
                doc = odafc.readfile(file_path)
                return doc, "odafc", None
        except Exception as exc:
            errors.append(f"odafc: {exc}")

        return None, "failed", " | ".join(errors)

    return None, "unsupported", f"Unsupported CAD extension: {ext}"

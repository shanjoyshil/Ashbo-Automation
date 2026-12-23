"""Build a clean, self-contained Portable Python + One-Click .bat bundle for USB sharing."""

from __future__ import annotations

import shutil
import site
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = ROOT_DIR / "portable_package" / "Operations_Automation_Portal"

APP_DIRS = ("core", "infrastructure", "processes", "web", "config")
APP_FILES = ("run_server.py", "requirements.txt", "Start_Portal.bat", "Stop_Portal.bat")
RUNTIME_DATA_SUBDIRS = (
    "cdr_files",
    "generated_reports",
    "ir_evening_exports",
    "ir_unbill",
    "local_import",
    "source_files",
)

# Exact third-party packages & metadata needed at runtime (no dev/test/db bloat)
RUNTIME_SITE_ITEMS = (
    "blinker",
    "click",
    "colorama",
    "dateutil",
    "dotenv",
    "et_xmlfile",
    "flask",
    "itsdangerous",
    "jinja2",
    "markupsafe",
    "numpy",
    "numpy.libs",
    "openpyxl",
    "pandas",
    "pandas.libs",
    "pywin32_system32",
    "six.py",
    "tzdata",
    "waitress",
    "werkzeug",
    "win32",
    "win32com",
    "win32comext",
    "yaml",
    "_yaml",
    "msoffcrypto",
    "olefile",
    "lxml",
    "bs4",
    "html5lib",
    "xlrd",
    "cryptography",
    "cffi",
    "pycparser",
    "pythoncom.py",
    "pywin32.pth",
    "typing_extensions.py",
)

RUNTIME_DIST_PREFIXES = (
    "blinker-",
    "cffi-",
    "click-",
    "colorama-",
    "cryptography-",
    "et_xmlfile-",
    "flask-",
    "itsdangerous-",
    "jinja2-",
    "markupsafe-",
    "msoffcrypto-",
    "numpy-",
    "olefile-",
    "openpyxl-",
    "pandas-",
    "pycparser-",
    "python_dateutil-",
    "python_dotenv-",
    "pywin32-",
    "pyyaml-",
    "six-",
    "typing_extensions-",
    "tzdata-",
    "waitress-",
    "werkzeug-",
)

EXCLUDED_STDLIB_DIRS = {"test", "tkinter", "idlelib", "ensurepip", "turtledemo", "venv"}
EXCLUDED_DLL_PREFIXES = ("tk", "tcl", "_tkinter", "_test")

README_TEXT = """Operations Automation Portal - Portable Desktop Edition
===========================================================

How to Use on Any Windows PC (No Hosting Required):
1. Copy the entire 'Operations_Automation_Portal' folder from your pendrive
   to your PC (for example: Desktop or D:\\Operations_Automation_Portal).
   (Recommended: run from local disk rather than directly from USB for speed
   and write permissions.)
2. Make sure Classic Outlook Desktop is open and signed in on that PC
   before running 'Credit Limit Request Processing' or 'IR Report (Evening)'.
3. Double-click 'Start_Portal.bat'.
   - The bundled Portable Python server starts automatically on port 5000.
   - Your default browser will open http://127.0.0.1:5000 automatically.
4. To stop the background server cleanly, double-click 'Stop_Portal.bat'
   (or close the minimized server taskbar window).

Included Data & Rules:
- All preconfigured report rules are stored in 'data\\report_rules.json'.
- Uploaded source files and exported reports stay locally on that user's PC
  under 'data\\' and the app folder.
- Server logs are written to 'logs\\portal_server.log'.
"""


def _ignore_junk(_dir: str, names: list[str]) -> set[str]:
    return {
        n
        for n in names
        if n == "__pycache__" or n.endswith((".pyc", ".pyo"))
    }


def _copy_app_files(dest_dir: Path) -> None:
    for folder in APP_DIRS:
        src = ROOT_DIR / folder
        if src.is_dir():
            shutil.copytree(src, dest_dir / folder, ignore=_ignore_junk)

    for fname in APP_FILES:
        src = ROOT_DIR / fname
        if src.is_file():
            shutil.copy2(src, dest_dir / fname)

    data_dest = dest_dir / "data"
    data_dest.mkdir(parents=True, exist_ok=True)
    rules_src = ROOT_DIR / "data" / "report_rules.json"
    if rules_src.is_file():
        shutil.copy2(rules_src, data_dest / "report_rules.json")

    for sub in RUNTIME_DATA_SUBDIRS:
        (data_dest / sub).mkdir(parents=True, exist_ok=True)

    # 1. Complete IR Unbill Data (manifest, Database.xlsx, Database.csv, sources, templates, kam_mapping, reports)
    ir_unbill_src = ROOT_DIR / "data" / "ir_unbill"
    if ir_unbill_src.is_dir():
        shutil.copytree(ir_unbill_src, data_dest / "ir_unbill", dirs_exist_ok=True, ignore=_ignore_junk)

    # 2. Source files manifest
    src_manifest = ROOT_DIR / "data" / "source_files" / "manifest.json"
    if src_manifest.is_file():
        (data_dest / "source_files").mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_manifest, data_dest / "source_files" / "manifest.json")

    # 3. ubill_test_data reference folder (contains KAM mapping and test files)
    test_data_src = ROOT_DIR / "ubill_test_data"
    if test_data_src.is_dir():
        shutil.copytree(test_data_src, dest_dir / "ubill_test_data", dirs_exist_ok=True, ignore=_ignore_junk)

    (dest_dir / "logs").mkdir(parents=True, exist_ok=True)
    (dest_dir / "README_PORTABLE.txt").write_text(README_TEXT, encoding="utf-8")


def _copy_portable_python(dest_dir: Path) -> Path:
    base_py = Path(sys.base_prefix).resolve()
    py_dest = dest_dir / "python_runtime"
    py_dest.mkdir(parents=True, exist_ok=True)

    # Top-level interpreter binaries & VC runtime DLLs
    for item in base_py.iterdir():
        if item.is_file() and item.name.lower().endswith((".exe", ".dll", ".txt")):
            if "test" in item.name.lower():
                continue
            shutil.copy2(item, py_dest / item.name)

    # Standard library DLLs
    dlls_src = base_py / "DLLs"
    if dlls_src.is_dir():
        dlls_dest = py_dest / "DLLs"
        dlls_dest.mkdir(parents=True, exist_ok=True)
        for item in dlls_src.iterdir():
            if item.is_file():
                low = item.name.lower()
                if low.startswith(EXCLUDED_DLL_PREFIXES) or low.endswith((".ico", ".lib")):
                    continue
                shutil.copy2(item, dlls_dest / item.name)

    # Python standard library (excluding site-packages & dev/GUI modules)
    lib_src = base_py / "Lib"
    lib_dest = py_dest / "Lib"
    lib_dest.mkdir(parents=True, exist_ok=True)

    for item in lib_src.iterdir():
        if item.name == "site-packages":
            continue
        if item.is_dir():
            if item.name in EXCLUDED_STDLIB_DIRS or item.name == "__pycache__":
                continue
            shutil.copytree(item, lib_dest / item.name, ignore=_ignore_junk)
        elif item.is_file() and not item.name.endswith((".pyc", ".pyo")):
            shutil.copy2(item, lib_dest / item.name)

    # Filtered runtime site-packages
    sp_candidates = [Path(p) for p in site.getsitepackages() if Path(p).name == "site-packages"]
    sp_src = sp_candidates[0] if sp_candidates else (lib_src / "site-packages")
    sp_dest = lib_dest / "site-packages"
    sp_dest.mkdir(parents=True, exist_ok=True)

    for name in RUNTIME_SITE_ITEMS:
        src = sp_src / name
        if not src.exists():
            continue
        if src.is_dir():
            shutil.copytree(src, sp_dest / name, ignore=_ignore_junk)
        else:
            shutil.copy2(src, sp_dest / name)

    for f in sp_src.glob("_cffi_backend*"):
        shutil.copy2(f, sp_dest / f.name)

    for item in sp_src.iterdir():
        if item.is_dir() and item.name.endswith(".dist-info"):
            if item.name.lower().startswith(RUNTIME_DIST_PREFIXES):
                shutil.copytree(item, sp_dest / item.name, ignore=_ignore_junk)

    # Also copy pywin32 COM DLLs directly beside python.exe so Outlook COM works cleanly with -I -s
    pywin_sys32 = sp_dest / "pywin32_system32"
    if pywin_sys32.is_dir():
        for dll in pywin_sys32.glob("*.dll"):
            shutil.copy2(dll, py_dest / dll.name)

    return py_dest / "python.exe"


def build_bundle(dest_dir: Path = DEFAULT_OUT_DIR) -> Path:
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    _copy_app_files(dest_dir)
    portable_python = _copy_portable_python(dest_dir)

    # Smoke-test the bundle in isolated runtime mode (-s) without host site-packages
    smoke_code = (
        "import os, sys; "
        "sys.path.insert(0, os.getcwd()); "
        "import run_server; run_server._configure_portable_environment(); "
        "import flask, waitress, pandas, openpyxl, yaml, dotenv, win32com.client, pythoncom; "
        "import msoffcrypto, cryptography, cffi; "
        "from processes.ir_unbill.service import IRUnbillService; "
        "s = IRUnbillService(); "
        "pwd = s.get_slot_password('roaming_subscribers'); "
        "assert pwd, 'Password missing'; "
        "df = s.read_dataframe('data/ir_unbill/sources/roaming_subscribers.xlsx', password=pwd); "
        "assert len(df) > 0, 'Decryption failed'; "
        "from web.app import create_app; "
        "app = create_app(); "
        "c = app.test_client(); "
        "assert c.get('/').status_code == 200; "
        "assert c.get('/credit-limit').status_code == 200; "
        "assert c.get('/ir-evening').status_code == 200; "
        "assert c.get('/ir-unbill').status_code == 200; "
        "print('PORTABLE_BUNDLE_OK')"
    )
    res = subprocess.run(
        [str(portable_python), "-I", "-s", "-c", smoke_code],
        cwd=str(dest_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or "PORTABLE_BUNDLE_OK" not in res.stdout:
        raise RuntimeError(
            f"Portable bundle verification failed (code {res.returncode}):\n"
            f"STDOUT: {res.stdout}\nSTDERR: {res.stderr}"
        )

    total_bytes = sum(f.stat().st_size for f in dest_dir.rglob("*") if f.is_file())
    print(f"Created verified portable bundle at: {dest_dir}")
    print(f"Total bundle size: {total_bytes / (1024 * 1024):.1f} MB")

    # Create a single ZIP archive for ultra-fast pendrive copying
    zip_dest = dest_dir.parent / dest_dir.name
    print(f"Archiving into single ZIP for easy USB transfer: {zip_dest}.zip ...")
    shutil.make_archive(str(zip_dest), "zip", root_dir=str(dest_dir.parent), base_dir=dest_dir.name)
    zip_path = Path(f"{zip_dest}.zip")
    if zip_path.is_file():
        zip_mb = zip_path.stat().st_size / (1024 * 1024)
        print(f"ZIP package created: {zip_path} ({zip_mb:.1f} MB)")

    return dest_dir


if __name__ == "__main__":
    build_bundle()

"""Build a clean, self-contained Portable Python + One-Click .bat bundle for USB sharing."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import site
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = ROOT_DIR / "portable_package" / "Operations_Automation_Portal"

APP_DIRS = ("core", "infrastructure", "processes", "web", "config")
APP_FILES = (
    "run_server.py",
    "cloud_sync.py",
    "requirements.txt",
    ".env.example",
    "scripts/portal_launcher.py",
    "docs/USER_MANUAL.md",
)

PORTABLE_START_BAT = """@echo off
setlocal EnableExtensions
set "BUNDLE_ROOT=%~dp0"
set "APP_DIR=%BUNDLE_ROOT%app\\"
set "PORTAL_SHORTCUT_TARGET=%~f0"
cd /d "%APP_DIR%"
set "PY="
set "PY_FLAGS="

if exist "%APP_DIR%python_runtime\\python.exe" goto USE_BUNDLED
goto TRY_HOST_PY

:USE_BUNDLED
set "PY=%APP_DIR%python_runtime\\python.exe"
set "PY_FLAGS=-s"
set "PATH=%APP_DIR%python_runtime;%APP_DIR%python_runtime\\Lib\\site-packages\\pywin32_system32;%PATH%"
goto RUN

:TRY_HOST_PY
where py >nul 2>&1
if not errorlevel 1 goto USE_PY_LAUNCHER
where python >nul 2>&1
if not errorlevel 1 goto USE_PYTHON
goto NO_PYTHON

:USE_PY_LAUNCHER
set "PY=py"
py -3.12 --version >nul 2>&1
if not errorlevel 1 (
    set "PY_FLAGS=-3.12"
) else (
    set "PY_FLAGS=-3"
)
goto RUN

:USE_PYTHON
set "PY=python"
goto RUN

:NO_PYTHON
echo [ERROR] Portable Python runtime was not found.
echo Keep the 'app' folder next to Start_Portal.bat.
echo Extract the full ZIP again and run Start_Portal.bat from the extracted folder.
if "%PORTAL_NO_PAUSE%"=="1" exit /b 1
echo.
pause
exit /b 1

:RUN
echo ============================================================
echo   Operations Automation Portal - Local Desktop Launcher
echo ============================================================
"%PY%" %PY_FLAGS% "%APP_DIR%scripts\\portal_launcher.py" %*
set "RC=%ERRORLEVEL%"
if "%RC%"=="0" exit /b 0
echo.
echo Portal could not start. See app\\logs\\portal_server.log for details.
if "%PORTAL_NO_PAUSE%"=="1" exit /b %RC%
echo Press any key to close this window...
pause >nul
exit /b %RC%
"""

PORTABLE_STOP_BAT = """@echo off
setlocal EnableExtensions
set "BUNDLE_ROOT=%~dp0"
set "APP_DIR=%BUNDLE_ROOT%app\\"
cd /d "%APP_DIR%"
set "PY="
set "PY_FLAGS="

if exist "%APP_DIR%python_runtime\\python.exe" goto USE_BUNDLED
goto TRY_HOST_PY

:USE_BUNDLED
set "PY=%APP_DIR%python_runtime\\python.exe"
set "PY_FLAGS=-s"
goto RUN

:TRY_HOST_PY
where py >nul 2>&1
if not errorlevel 1 goto USE_PY_LAUNCHER
where python >nul 2>&1
if not errorlevel 1 goto USE_PYTHON
goto FALLBACK_POWERSHELL

:USE_PY_LAUNCHER
set "PY=py"
py -3.12 --version >nul 2>&1
if not errorlevel 1 (
    set "PY_FLAGS=-3.12"
) else (
    set "PY_FLAGS=-3"
)
goto RUN

:USE_PYTHON
set "PY=python"
goto RUN

:RUN
"%PY%" %PY_FLAGS% "%APP_DIR%scripts\\portal_launcher.py" --stop
exit /b %ERRORLEVEL%

:FALLBACK_POWERSHELL
powershell -NoProfile -Command "$conns = Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue; if ($conns) { foreach ($c in $conns) { Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue; Write-Host ('Stopped portal server PID ' + $c.OwningProcess) } } else { Write-Host 'No server running on port 5000.' }"
timeout /t 2 >nul
exit /b 0
"""

PORTABLE_README_TXT = """Operations Automation Portal — Quick Start
==========================================

1. Extract this entire ZIP folder to a writable location (e.g. Desktop or Documents).
   Keep the 'app' folder next to Start_Portal.bat.
2. Double-click 'Start_Portal.bat' to launch the portal.
   - Your browser will open automatically (http://127.0.0.1:5000).
   - Sign in using your User ID and Password.
   - A Desktop shortcut ('Operations Automation Portal') is created automatically on first run.
3. Double-click 'Stop_Portal.bat' when you want to stop the local server.

Troubleshooting:
- Check app\\logs\\portal_server.log if the portal fails to start.
- For Outlook features, make sure Classic Outlook Desktop is open on your PC.
"""

# Config/rules files that must travel with the portable package so it behaves
# exactly like the configured system on the first run on another PC.
PORTABLE_DATA_FILES = (
    "report_rules.json",
    "credit_limit_rules.json",
    "ir_evening_rules.json",
    "admin_config.json",
)

# Do NOT copy live customer/operational data folders into distributable ZIPs.
# Users upload or populate their own local data on first run.
DATA_COPY_DIRS = ()

RUNTIME_DATA_SUBDIRS = (
    "cdr_files",
    "generated_reports",
    "ir_evening_exports",
    "ir_status",
    "ir_unbill",
    "local_import",
    "outputs",
    "payment",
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

# Extra Visual C++ runtime DLLs for numpy/pandas/pywin32 on PCs without VC++ Redistributable
VC_RUNTIME_DLLS = (
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "msvcp140_atomic_wait.dll",
    "msvcp140_codecvt_ids.dll",
    "concrt140.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "vcruntime140_threads.dll",
)

EXCLUDED_STDLIB_DIRS = {"test", "tkinter", "idlelib", "ensurepip", "turtledemo", "venv"}
EXCLUDED_DLL_PREFIXES = ("tk", "tcl", "_tkinter", "_test")

README_TEXT = """Operations Automation Portal - Portable Desktop Edition
===========================================================

IMPORTANT: Extract the ZIP fully before running.
1. Right-click the ZIP -> Extract All -> choose Desktop or D:\\.
   Do NOT run Start_Portal.bat from inside the ZIP preview or directly from a
   slow/read-only pendrive.
2. Open the extracted 'Operations_Automation_Portal' folder.
   Keep all folders together next to Start_Portal.bat:
   python_runtime, scripts, data, core, infrastructure, processes, web, config.
3. Double-click 'Start_Portal.bat'.
   - No Python installation is needed on that PC. The bundled python_runtime
     starts the local server automatically.
   - First startup can take 10-30 seconds. The browser opens automatically.
   - Default URL: http://127.0.0.1:5000
     If port 5000 is busy, the launcher automatically picks the next free port
     and opens the correct URL.
4. To stop the server, double-click 'Stop_Portal.bat'.

Requirements on the target PC:
- 64-bit Windows 10/11.
- Classic Outlook Desktop open and signed in on that PC before using Outlook
  features (Credit Limit Request Processing / IR Report Evening).
- Internet/browser is only needed for local web UI; all data stays on the PC.

Included Data & Rules:
- Report rules: data\\report_rules.json
- Credit Limit rules: data\\credit_limit_rules.json
- IR Evening rules: data\\ir_evening_rules.json
- Rules Studio admin password hash: data\\admin_config.json
- IR Unbill sources/database/reports: data\\ir_unbill\\
- IR Status Current Balance report, field mapping, enabled fields, manual values & download template: data\\ir_status\\
- Payment templates/rules/database: data\\payment\\
- Preloaded source files: data\\source_files\\

Troubleshooting:
- If the browser does not open, manually open the URL printed by the launcher.
- If startup fails, check logs\\portal_server.log.
- If Windows blocks a file extracted from a downloaded ZIP, right-click the
  ZIP -> Properties -> check 'Unblock' before extracting again.
- Passwords saved in this portable package are portable-encrypted so the folder
  continues to work when copied to another PC.
"""


def _ignore_junk(_dir: str, names: list[str]) -> set[str]:
    return {
        n
        for n in names
        if n == "__pycache__" or n.endswith((".pyc", ".pyo"))
    }


def _copy_sanitized_env(app_dir: Path) -> None:
    """Copy local .env into the portable bundle without any server-side secrets."""
    src_env = ROOT_DIR / ".env"
    if not src_env.is_file():
        return
    safe_lines: list[str] = []
    for line in src_env.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip().upper()
            if "SERVICE_ROLE" in key or "CRON_SECRET" in key or key == "FLASK_SECRET_KEY":
                continue
        safe_lines.append(line)
    (app_dir / ".env").write_text("\n".join(safe_lines) + "\n", encoding="utf-8")


def _copy_app_files(bundle_dir: Path) -> Path:
    app_dir = bundle_dir / "app"
    app_dir.mkdir(parents=True, exist_ok=True)

    for folder in APP_DIRS:
        src = ROOT_DIR / folder
        if src.is_dir():
            shutil.copytree(src, app_dir / folder, ignore=_ignore_junk)

    for rel_path in APP_FILES:
        src = ROOT_DIR / rel_path
        if not src.is_file():
            raise FileNotFoundError(f"Required application file is missing: {src}")
        dest = app_dir / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)

    _copy_sanitized_env(app_dir)

    data_dest = app_dir / "data"
    data_dest.mkdir(parents=True, exist_ok=True)
    for filename in PORTABLE_DATA_FILES:
        src = ROOT_DIR / "data" / filename
        if src.is_file():
            shutil.copy2(src, data_dest / filename)

    for sub in RUNTIME_DATA_SUBDIRS:
        (data_dest / sub).mkdir(parents=True, exist_ok=True)

    for folder in DATA_COPY_DIRS:
        src = ROOT_DIR / "data" / folder
        if src.is_dir():
            shutil.copytree(src, data_dest / folder, dirs_exist_ok=True, ignore=_ignore_junk)

    # ubill_test_data reference folder (contains KAM mapping and test files)
    test_data_src = ROOT_DIR / "ubill_test_data"
    if test_data_src.is_dir():
        shutil.copytree(test_data_src, app_dir / "ubill_test_data", dirs_exist_ok=True, ignore=_ignore_junk)

    (app_dir / "logs").mkdir(parents=True, exist_ok=True)

    # Clean top-level user-facing files only: Start_Portal.bat, Stop_Portal.bat, README.txt, app/
    (bundle_dir / "Start_Portal.bat").write_text(PORTABLE_START_BAT, encoding="utf-8")
    (bundle_dir / "Stop_Portal.bat").write_text(PORTABLE_STOP_BAT, encoding="utf-8")
    (bundle_dir / "README.txt").write_text(PORTABLE_README_TXT, encoding="utf-8")
    return app_dir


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

    # Add VC++ runtime DLLs needed by numpy/pandas/pywin32 on a clean Windows PC
    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    for dll_name in VC_RUNTIME_DLLS:
        target = py_dest / dll_name
        source = system32 / dll_name
        if not target.exists() and source.is_file():
            shutil.copy2(source, target)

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

    # Also copy pywin32 COM DLLs directly beside python.exe so Outlook COM works cleanly with -s
    pywin_sys32 = sp_dest / "pywin32_system32"
    if pywin_sys32.is_dir():
        for dll in pywin_sys32.glob("*.dll"):
            shutil.copy2(dll, py_dest / dll.name)

    return py_dest / "python.exe"


def _prepare_portable_data(dest_dir: Path) -> None:
    """Make passwords portable across PCs and mark the bundle as portable mode.

    Windows DPAPI tokens are tied to the build PC/user and cannot be decrypted on
    another PC. For the portable bundle, decrypt them on the build PC and rewrite
    them with ENC1 using a fresh package-local master key that travels in data\\.local_master_key.
    """
    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))
    from core.security import _symmetric_encrypt, dpapi_decrypt
    from core.storage import atomic_write_json

    data_dir = dest_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    portable_key = secrets.token_bytes(32)
    (data_dir / ".local_master_key").write_text(portable_key.hex(), encoding="utf-8")
    (data_dir / ".portable_mode").write_text("portable\n", encoding="utf-8")

    manifest_path = data_dir / "ir_unbill" / "manifest.json"
    if not manifest_path.is_file():
        return

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    changed = False

    def _to_portable(value):
        nonlocal changed
        if value is None:
            return value
        if not isinstance(value, str):
            return value
        token = value.strip()
        if not token:
            return value
        if token.startswith(("DPAPI:", "ENC1:", "B64:")):
            plain = dpapi_decrypt(token)
            if not plain:
                raise RuntimeError(
                    "Could not decrypt a saved IR Unbill password from the source manifest. "
                    "Open the source portal on this PC and verify the saved password first."
                )
        else:
            plain = token
        changed = True
        return _symmetric_encrypt(plain, portable_key)

    if manifest.get("excel_password"):
        manifest["excel_password"] = _to_portable(manifest["excel_password"])

    passwords = manifest.get("excel_passwords")
    if isinstance(passwords, dict):
        for key, value in list(passwords.items()):
            if value:
                passwords[key] = _to_portable(value)

    if changed:
        atomic_write_json(manifest_path, manifest, indent=2, ensure_ascii=False)


def _write_zip(bundle_dir: Path) -> Path:
    zip_dest = bundle_dir.parent / bundle_dir.name
    zip_path = Path(f"{zip_dest}.zip")
    print(f"Archiving into single ZIP for easy USB transfer: {zip_path} ...")
    if zip_path.exists():
        zip_path.unlink()
    shutil.make_archive(str(zip_dest), "zip", root_dir=str(bundle_dir.parent), base_dir=bundle_dir.name)
    return zip_path


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http_json(url: str, timeout: float = 15.0):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _verify_extracted_package(zip_path: Path) -> None:
    """Extract the final ZIP to a path with spaces/parentheses and test it like another PC."""
    temp_root = Path(tempfile.mkdtemp(prefix="Portal Test (USB) "))
    bundle_dir = temp_root / "Operations_Automation_Portal"
    app_dir = bundle_dir / "app"
    log_tail = ""
    try:
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(temp_root)

        top_level_names = {p.name for p in bundle_dir.iterdir()}
        expected_top = {"Start_Portal.bat", "Stop_Portal.bat", "README.txt", "app"}
        if top_level_names != expected_top:
            raise RuntimeError(
                f"ZIP verification failed: unexpected top-level entries {sorted(top_level_names)}"
            )

        bundled_python = app_dir / "python_runtime" / "python.exe"
        if not bundled_python.is_file():
            raise RuntimeError("ZIP verification failed: bundled app/python_runtime/python.exe is missing.")

        system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        system32 = system_root / "System32"
        powershell_dir = system32 / "WindowsPowerShell" / "v1.0"

        # 1) Isolated runtime + data + password decryption checks (no host Python on PATH)
        smoke_code = (
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "root = Path(os.getcwd())\n"
            "sys.path.insert(0, str(root))\n"
            "assert (root / 'data' / '.portable_mode').is_file(), 'portable marker missing'\n"
            "assert (root / 'data' / '.local_master_key').is_file(), 'local master key missing'\n"
            "assert (root / 'data' / 'admin_config.json').is_file(), 'admin config missing'\n"
            "import flask, waitress, pandas, openpyxl, yaml, dotenv, cryptography, cffi\n"
            "import pythoncom, win32com.client\n"
            "from core.security import dpapi_encrypt, dpapi_decrypt\n"
            "tok = dpapi_encrypt('portable-roundtrip-check')\n"
            "assert tok.startswith('ENC1:'), tok[:20]\n"
            "assert dpapi_decrypt(tok) == 'portable-roundtrip-check'\n"
            "from processes.ir_evening.rules import load_rules\n"
            "rules = load_rules()\n"
            "assert len(rules.get('card_update_extra_triggers', [])) >= 6, rules\n"
            "assert rules.get('easypay_triggers'), rules\n"
            "from processes.credit_limit.rules import load_credit_limit_rules\n"
            "assert load_credit_limit_rules().get('accept_keywords'), 'credit limit rules missing'\n"
            "assert (root / 'cloud_sync.py').is_file(), 'cloud_sync.py missing'\n"
            "assert (root / '.env.example').is_file(), '.env.example missing'\n"
            "assert not (root / 'data' / 'ir_unbill' / 'sources' / 'roaming_subscribers.xlsx').exists(), 'customer data must not be bundled'\n"
            "assert not (root / 'data' / 'ir_status' / 'current_balance' / 'current_balance_index.json').exists(), 'customer index must not be bundled'\n"
            "from processes.ir_unbill.service import IRUnbillService\n"
            "svc = IRUnbillService()\n"
            "assert isinstance(svc.get_manifest(), dict), 'clean manifest fallback failed'\n"
            "assert (root / 'processes' / 'ir_status' / 'templates' / 'M_IR Status.xlsx').is_file(), 'built-in IR Status template missing'\n"
            "from web.app import create_app\n"
            "app = create_app()\n"
            "client = app.test_client()\n"
            "for path in ['/', '/health', '/ready', '/dashboard?team=ir', '/credit-limit', '/ir-evening', '/ir-unbill', '/ir-status', '/ir-status/rules', '/ir-status/api/config', '/ir-status/api/template/download', '/payment', '/ir-evening/api/rules']:\n"
            "    resp = client.get(path)\n"
            "    assert resp.status_code == 200, (path, resp.status_code)\n"
            "ir_cfg = client.get('/ir-status/api/config').get_json()\n"
            "manual_fields = {f['key']: f for f in ir_cfg.get('fields', []) if f.get('source') == 'manual'}\n"
            "assert manual_fields.get('hlr_status', {}).get('manual_value') == 'Active', 'manual IR Status fields missing'\n"
            "assert manual_fields.get('barring_reason', {}).get('manual_value') == 'N/A', 'manual IR Status fields missing'\n"
            "bulk_export = client.post('/ir-status/api/ir-status/download-bulk-excel', json={'items': [{'msisdn': '8801844221919', 'hlr_status': 'Active', 'barring_reason': 'N/A'}]})\n"
            "assert bulk_export.status_code == 200, bulk_export.status_code\n"
            "print('PORTABLE_BUNDLE_OK')\n"
        )
        isolated_env = os.environ.copy()
        isolated_env.pop("PYTHONPATH", None)
        isolated_env.pop("PYTHONHOME", None)
        isolated_env.pop("PORT", None)
        isolated_env["PORTAL_PORTABLE"] = "1"
        isolated_env["PYTHONIOENCODING"] = "utf-8"
        isolated_env["PATH"] = os.pathsep.join(
            [
                str(app_dir / "python_runtime"),
                str(app_dir / "python_runtime" / "Lib" / "site-packages" / "pywin32_system32"),
                str(system32),
                str(system_root),
                str(powershell_dir),
            ]
        )
        smoke_res = subprocess.run(
            [str(bundled_python), "-I", "-s", "-c", smoke_code],
            cwd=str(app_dir),
            env=isolated_env,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if smoke_res.returncode != 0 or "PORTABLE_BUNDLE_OK" not in smoke_res.stdout:
            log_file = app_dir / "logs" / "portal_server.log"
            if log_file.is_file():
                log_tail = log_file.read_text(encoding="utf-8", errors="replace")[-3000:]
            raise RuntimeError(
                "Portable package isolated verification failed "
                f"(code {smoke_res.returncode}):\nSTDOUT: {smoke_res.stdout}\n"
                f"STDERR: {smoke_res.stderr}\nLOG: {log_tail}"
            )

        # 2) End-to-end test of Start_Portal.bat -> launcher -> Waitress -> API -> Stop_Portal.bat
        port = _find_free_port()
        launcher_env = os.environ.copy()
        launcher_env["PORTAL_NO_PAUSE"] = "1"
        launcher_env["PORTAL_NO_SHORTCUT"] = "1"
        launcher_env["AUTH_ENABLED"] = "false"
        launcher_env.pop("PORT", None)
        launcher_env.pop("PYTHONPATH", None)
        launcher_env.pop("PYTHONHOME", None)
        launcher_env.pop("PORTAL_PORTABLE", None)
        launcher_env["PATH"] = os.pathsep.join(
            [
                str(app_dir / "python_runtime"),
                str(app_dir / "python_runtime" / "Lib" / "site-packages" / "pywin32_system32"),
                str(system32),
                str(system_root),
                str(powershell_dir),
            ]
        )
        start_res = subprocess.run(
            ["cmd", "/c", "call", str(bundle_dir / "Start_Portal.bat"), "--port", str(port), "--no-browser"],
            cwd=str(bundle_dir),
            env=launcher_env,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if start_res.returncode != 0:
            log_file = app_dir / "logs" / "portal_server.log"
            if log_file.is_file():
                log_tail = log_file.read_text(encoding="utf-8", errors="replace")[-3000:]
            raise RuntimeError(
                "Start_Portal.bat verification failed "
                f"(code {start_res.returncode}):\nSTDOUT: {start_res.stdout}\n"
                f"STDERR: {start_res.stderr}\nLOG: {log_tail}"
            )

        try:
            status, health = _http_json(f"http://127.0.0.1:{port}/health")
            assert status == 200 and health.get("status") == "ok", health
            status, rules_resp = _http_json(f"http://127.0.0.1:{port}/ir-evening/api/rules")
            assert status == 200, status
            assert len(rules_resp["rules"].get("card_update_extra_triggers", [])) >= 6, rules_resp
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=15) as root_resp:
                assert root_resp.status == 200
                body = root_resp.read()
                assert b"Ashbo Operations Portal" in body or b"Robi Credit operations" in body
        finally:
            stop_res = subprocess.run(
                ["cmd", "/c", "call", str(bundle_dir / "Stop_Portal.bat")],
                cwd=str(bundle_dir),
                env=launcher_env,
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
        if stop_res.returncode != 0:
            raise RuntimeError(
                "Stop_Portal.bat verification failed "
                f"(code {stop_res.returncode}):\nSTDOUT: {stop_res.stdout}\nSTDERR: {stop_res.stderr}"
            )
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and _port_open(port):
            time.sleep(0.3)
        if _port_open(port):
            raise RuntimeError(f"Stop_Portal.bat did not stop server on port {port}.")
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


def _has_local_pywin32() -> bool:
    try:
        import pythoncom  # noqa: F401
        import win32com.client  # noqa: F401
        return True
    except ImportError:
        return False


def build_bundle(dest_dir: Path = DEFAULT_OUT_DIR) -> Path:
    # Preserve existing bundled python_runtime if the build host Python lacks pywin32
    preserved_runtime: Path | None = None
    existing_runtime_candidates = [
        dest_dir / "app" / "python_runtime",
        dest_dir / "python_runtime",
    ]
    if not _has_local_pywin32():
        for candidate in existing_runtime_candidates:
            if (candidate / "python.exe").is_file():
                preserved_runtime = Path(tempfile.mkdtemp(prefix="portal_runtime_preserve_")) / "python_runtime"
                shutil.move(str(candidate), str(preserved_runtime))
                print(f"Preserving existing bundled python_runtime ({candidate})...")
                break

    try:
        if dest_dir.exists():
            shutil.rmtree(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)

        app_dir = _copy_app_files(dest_dir)
        if preserved_runtime is not None:
            shutil.move(str(preserved_runtime), str(app_dir / "python_runtime"))
            preserved_runtime = None
        else:
            _copy_portable_python(app_dir)
        _prepare_portable_data(app_dir)
    finally:
        if preserved_runtime is not None and preserved_runtime.parent.exists():
            shutil.rmtree(preserved_runtime.parent, ignore_errors=True)

    zip_path = _write_zip(dest_dir)
    print("Verifying the extracted portable package like a clean target PC...")
    _verify_extracted_package(zip_path)

    total_bytes = sum(f.stat().st_size for f in dest_dir.rglob("*") if f.is_file())
    print(f"Created verified portable bundle at: {dest_dir}")
    print(f"Total bundle size: {total_bytes / (1024 * 1024):.1f} MB")
    if zip_path.is_file():
        zip_mb = zip_path.stat().st_size / (1024 * 1024)
        print(f"ZIP package created: {zip_path} ({zip_mb:.1f} MB)")

    return dest_dir


if __name__ == "__main__":
    build_bundle()

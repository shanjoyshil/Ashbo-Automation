"""Portable one-click launcher for the Operations Automation Portal.

Handles:
- Starting the bundled Python/Waitress server in the background
- Reusing an already running portal or choosing a free local port
- Waiting for the health endpoint and opening the default browser
- Clean shutdown via --stop and status checks via --status

Uses only the Python standard library so it also works with host Python fallback.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
LOGS_DIR = ROOT_DIR / "logs"
LOG_FILE = LOGS_DIR / "portal_server.log"
PID_FILE = LOGS_DIR / "portal_server.pid"
PORT_FILE = LOGS_DIR / "portal_server.port"

DEFAULT_PORT = 5000
PORT_SCAN_LIMIT = 20
STARTUP_TIMEOUT_SECONDS = 45
PORTAL_ROOT_MARKER = b"Ashbo Operations Portal"
# When authentication is enabled, "/" redirects to the branded login page.
PORTAL_LOGIN_MARKER = b"Robi Credit operations"


def _http_get(
    url: str,
    timeout: float = 1.5,
    headers: Optional[dict] = None,
) -> Tuple[Optional[int], bytes]:
    try:
        req = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, response.read(262144)
    except Exception:
        return None, b""


def is_portal_running(port: int) -> bool:
    """Return True only when the local port serves this portal (not another app)."""
    base_url = f"http://127.0.0.1:{port}"
    status, body = _http_get(f"{base_url}/health", timeout=1.2)
    if status != 200:
        return False
    try:
        payload = json.loads(body.decode("utf-8", errors="replace"))
    except Exception:
        return False
    if payload.get("status") != "ok" or not payload.get("storage_ready"):
        return False
    root_status, root_body = _http_get(
        f"{base_url}/",
        timeout=1.5,
        headers={"Accept": "text/html"},
    )
    return root_status == 200 and (
        PORTAL_ROOT_MARKER in root_body or PORTAL_LOGIN_MARKER in root_body
    )


def _port_available(port: int) -> bool:
    if not (1 <= port <= 65535):
        return False
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _read_int_file(path: Path) -> Optional[int]:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except Exception:
        return None


def _write_runtime_files(pid: int, port: int) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(pid), encoding="utf-8")
    PORT_FILE.write_text(str(port), encoding="utf-8")


def _clear_runtime_files() -> None:
    for path in (PID_FILE, PORT_FILE):
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass


def _tail_log(lines: int = 60) -> str:
    try:
        text = LOG_FILE.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return "(server log is not available yet)"
    tail = text.splitlines()[-lines:]
    return "\n".join(tail) if tail else "(server log is empty)"


def _select_port(explicit_port: Optional[int]) -> Tuple[int, str]:
    """Return (port, mode) where mode is 'running' or 'start'."""
    if explicit_port is not None:
        if is_portal_running(explicit_port):
            return explicit_port, "running"
        if not _port_available(explicit_port):
            raise RuntimeError(
                f"Port {explicit_port} is already used by another application. "
                "Close that application or run Start_Portal.bat without --port."
            )
        return explicit_port, "start"

    if is_portal_running(DEFAULT_PORT):
        return DEFAULT_PORT, "running"
    if _port_available(DEFAULT_PORT):
        return DEFAULT_PORT, "start"

    for port in range(DEFAULT_PORT + 1, DEFAULT_PORT + 1 + PORT_SCAN_LIMIT):
        if _port_available(port):
            return port, "start"

    raise RuntimeError(
        f"No free local port found between {DEFAULT_PORT} and "
        f"{DEFAULT_PORT + PORT_SCAN_LIMIT}. Close other local servers and try again."
    )


def _is_bundled_runtime() -> bool:
    runtime_dir = (ROOT_DIR / "python_runtime").resolve()
    try:
        return runtime_dir in Path(sys.executable).resolve().parents
    except Exception:
        return False


def _is_portable_bundle() -> bool:
    return _is_bundled_runtime() or (ROOT_DIR / "data" / ".portable_mode").is_file()


def _open_browser(url: str) -> None:
    try:
        if os.name == "nt":
            os.startfile(url)  # type: ignore[attr-defined]
            return
    except Exception:
        pass
    try:
        webbrowser.open(url)
    except Exception:
        print(f"Could not open the browser automatically. Open this URL manually: {url}")


def _ensure_desktop_shortcut() -> None:
    """Create a Windows Desktop shortcut on first interactive portable run (best-effort)."""
    if os.name != "nt" or os.environ.get("PORTAL_NO_SHORTCUT") == "1":
        return
    target_env = (os.environ.get("PORTAL_SHORTCUT_TARGET") or "").strip()
    if target_env:
        target_path = Path(target_env).resolve()
    else:
        parent_bat = ROOT_DIR.parent / "Start_Portal.bat"
        root_bat = ROOT_DIR / "Start_Portal.bat"
        target_path = parent_bat if (ROOT_DIR.name == "app" and parent_bat.is_file()) else root_bat
    if not target_path.is_file():
        return

    ps_script = (
        "$desktop = [Environment]::GetFolderPath('Desktop'); "
        "if (-not $desktop) { exit 0 }; "
        "$lnk = Join-Path $desktop 'Operations Automation Portal.lnk'; "
        "$wsh = New-Object -ComObject WScript.Shell; "
        "$s = $wsh.CreateShortcut($lnk); "
        f"$s.TargetPath = '{str(target_path).replace(chr(39), chr(39) * 2)}'; "
        f"$s.WorkingDirectory = '{str(target_path.parent).replace(chr(39), chr(39) * 2)}'; "
        "$s.Description = 'Launch Operations Automation Portal'; "
        "$s.IconLocation = \"$env:SystemRoot\\System32\\shell32.dll,13\"; "
        "$s.Save()"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:
        pass


def _start_server(port: int) -> None:
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        (ROOT_DIR / "data").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(
            "The portal folder is not writable. Copy the extracted "
            "'Operations_Automation_Portal' folder to Desktop or D:\\ and try again."
        ) from exc

    server_script = ROOT_DIR / "run_server.py"
    if not server_script.is_file():
        raise RuntimeError(
            "run_server.py is missing. Extract the full ZIP again and keep all files together."
        )

    command = [sys.executable]
    if _is_bundled_runtime():
        command.append("-s")
    command.extend([str(server_script), "--port", str(port)])

    env = os.environ.copy()
    env.pop("PORT", None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if _is_portable_bundle():
        env["PORTAL_PORTABLE"] = "1"

    creationflags = 0
    if os.name == "nt":
        creationflags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )

    try:
        log_handle = open(LOG_FILE, "ab", buffering=0)
    except OSError as exc:
        raise RuntimeError(f"Could not open log file {LOG_FILE}: {exc}") from exc

    try:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        header = (
            f"\n[{timestamp}] Starting Operations Automation Portal on "
            f"http://127.0.0.1:{port} (python: {sys.executable})\n"
        )
        log_handle.write(header.encode("utf-8"))
        process = subprocess.Popen(
            command,
            cwd=str(ROOT_DIR),
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=env,
            creationflags=creationflags,
            close_fds=True,
        )
    except OSError as exc:
        raise RuntimeError(f"Could not start the portal server: {exc}") from exc
    finally:
        log_handle.close()

    _write_runtime_files(process.pid, port)

    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            _clear_runtime_files()
            raise RuntimeError(
                f"Server exited during startup (exit code {process.returncode}).\n"
                f"Recent log output:\n{_tail_log()}"
            )
        if is_portal_running(port):
            return
        time.sleep(0.5)

    try:
        process.terminate()
        process.wait(timeout=5)
    except Exception:
        try:
            process.kill()
        except Exception:
            pass
    _clear_runtime_files()
    raise RuntimeError(
        f"Server did not become ready within {STARTUP_TIMEOUT_SECONDS} seconds.\n"
        f"Recent log output:\n{_tail_log()}"
    )


def _find_listener_pids(port: int) -> List[int]:
    """Find PIDs listening on a local TCP port using Windows netstat."""
    if os.name != "nt":
        return []
    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except Exception:
        return []
    pids: List[int] = []
    needle = f":{port}"
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP":
            continue
        if not parts[1].endswith(needle) or parts[2] != "0.0.0.0:0":
            continue
        if parts[3].upper() != "LISTENING":
            continue
        try:
            pid = int(parts[4])
        except ValueError:
            continue
        if pid > 0 and pid not in pids:
            pids.append(pid)
    return pids


def _pid_command_line(pid: int) -> str:
    if os.name != "nt":
        return ""
    script = (
        f"$p = Get-CimInstance Win32_Process -Filter \"ProcessId = {int(pid)}\" "
        "-ErrorAction SilentlyContinue; if ($p) { $p.CommandLine }"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return (result.stdout or "").strip()
    except Exception:
        return ""


def _is_portal_server_pid(pid: int) -> bool:
    command_line = _pid_command_line(pid)
    if not command_line:
        return False
    return "run_server.py" in command_line.lower()


def _stop_portal(explicit_port: Optional[int]) -> int:
    saved_pid = _read_int_file(PID_FILE)
    saved_port = _read_int_file(PORT_FILE)
    candidate_ports: List[int] = []
    for port in (saved_port, explicit_port, DEFAULT_PORT):
        if port and port not in candidate_ports:
            candidate_ports.append(port)

    pids: List[int] = []
    if saved_pid and _is_portal_server_pid(saved_pid):
        pids.append(saved_pid)

    if not pids:
        for port in candidate_ports:
            if is_portal_running(port):
                for pid in _find_listener_pids(port):
                    if _is_portal_server_pid(pid) and pid not in pids:
                        pids.append(pid)
                if pids:
                    break

    if not pids:
        _clear_runtime_files()
        print("No running Operations Automation Portal server was found.")
        return 0

    for pid in pids:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except Exception:
            pass
        print(f"Stopped portal server PID {pid}.")

    _clear_runtime_files()
    return 0


def _status(explicit_port: Optional[int]) -> int:
    saved_port = _read_int_file(PORT_FILE)
    ports: List[int] = []
    for port in (saved_port, explicit_port, DEFAULT_PORT):
        if port and port not in ports:
            ports.append(port)
    for port in ports:
        if is_portal_running(port):
            pid = _read_int_file(PID_FILE)
            print(f"Portal is running at http://127.0.0.1:{port}" + (f" (PID {pid})" if pid else ""))
            return 0
    print("Portal is not running.")
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Start or stop the Operations Automation Portal.")
    parser.add_argument("--port", type=int, default=None, help="Use a specific local port.")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the browser.")
    parser.add_argument("--stop", action="store_true", help="Stop the running portal server.")
    parser.add_argument("--status", action="store_true", help="Show whether the portal is running.")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    if args.stop:
        return _stop_portal(args.port)
    if args.status:
        return _status(args.port)

    try:
        port, mode = _select_port(args.port)
        url = f"http://127.0.0.1:{port}"
        if mode == "running":
            print(f"Portal is already running at {url}. Opening browser...")
        else:
            print("Starting Operations Automation Portal...")
            print("Please wait, first startup can take 10-30 seconds...")
            _start_server(port)
            print(f"Portal is ready at {url}")
        if not args.no_browser:
            if _is_portable_bundle():
                _ensure_desktop_shortcut()
            _open_browser(url)
        return 0
    except KeyboardInterrupt:
        print("Startup cancelled.")
        return 130
    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

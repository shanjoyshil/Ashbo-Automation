"""
Production server entry point for the Credit / Operations Automation System.

Starts the Flask application using Waitress WSGI server for production use.

Usage:
    py run_server.py
    py run_server.py --port 8080
    set PORT=8080 && py run_server.py
"""

import os
import socket
import sys
from pathlib import Path


def _configure_portable_environment() -> None:
    """Ensure portable Python DLLs and UTF-8 logging work cleanly on any Windows PC."""
    project_root = str(Path(__file__).resolve().parent)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
        py_base = Path(sys.executable).resolve().parent
        candidates = [
            py_base,
            py_base / "Lib" / "site-packages" / "pywin32_system32",
        ]
        for candidate in candidates:
            if candidate.is_dir():
                try:
                    os.add_dll_directory(str(candidate))
                except Exception:
                    pass


def _load_auth_enabled_from_env_file() -> None:
    """Apply AUTH_ENABLED from local .env when running the server directly.

    core.config intentionally excludes AUTH_ENABLED from .env loading so pytest
    can control it purely via process environment variables. When operators run
    run_server.py (or Start_Portal.bat), honor .env unless AUTH_ENABLED is
    already explicitly set in the process environment.
    """
    if "AUTH_ENABLED" in os.environ:
        return
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.is_file():
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                raw = line.strip()
                if not raw or raw.startswith("#") or "=" not in raw:
                    continue
                key, _, value = raw.partition("=")
                if key.strip() == "AUTH_ENABLED":
                    os.environ["AUTH_ENABLED"] = value.strip().strip('"').strip("'")
                    return
    except Exception:
        pass


def _ensure_port_available(host: str, port: int) -> None:
    """Fail fast instead of stacking duplicate Waitress servers on the same port."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((host, port))
    except OSError as exc:
        print("=" * 60)
        print(f"ERROR: Port {port} on {host} is already in use ({exc}).")
        print("Another server instance may already be running.")
        print("Stop existing instances (e.g. Stop_Portal.bat) before starting a new one.")
        print("=" * 60)
        sys.exit(1)
    finally:
        sock.close()


def main() -> None:
    """
    Start the production WSGI server.
    Reads PORT from environment variable or command-line argument.
    Defaults to 127.0.0.1 (Localhost only) for confidentiality and network security.
    Pass --lan to bind to 0.0.0.0 if network sharing is explicitly desired.
    """
    _configure_portable_environment()
    _load_auth_enabled_from_env_file()
    port = 5000
    host = "127.0.0.1"
    cli_port = None

    if "--lan" in sys.argv:
        host = "0.0.0.0"
        os.environ.setdefault("PORTAL_ALLOW_REMOTE", "1")
        if not os.environ.get("PORTAL_ALLOWED_HOSTS"):
            lan_hosts = set()
            try:
                hostname = socket.gethostname()
                if hostname:
                    lan_hosts.add(hostname.lower())
                    for info in socket.getaddrinfo(hostname, None):
                        addr = info[4][0]
                        if addr:
                            lan_hosts.add(addr.lower())
            except OSError:
                pass
            if lan_hosts:
                os.environ["PORTAL_ALLOWED_HOSTS"] = ",".join(sorted(lan_hosts))

    args = sys.argv[1:]
    for index, arg in enumerate(args):
        if arg.startswith("--port="):
            try:
                cli_port = int(arg.split("=", 1)[1])
            except ValueError:
                print(f"Invalid port: {arg}. Using default port {port}.")
        elif arg == "--port" and index + 1 < len(args):
            try:
                cli_port = int(args[index + 1])
            except ValueError:
                print(f"Invalid port value. Using default port {port}.")

    # Precedence: explicit CLI --port > PORT environment variable > default 5000.
    if cli_port is not None:
        port = cli_port
    else:
        env_port = os.environ.get("PORT")
        if env_port:
            try:
                port = int(env_port)
            except ValueError:
                print(f"Invalid PORT environment variable: {env_port}. Using {port}.")

    _ensure_port_available(host, port)

    import core.config as _config
    from web.app import create_app
    app = create_app()

    sync_started = False
    if _config.AUTH_ENABLED and _config.SUPABASE_URL and _config.SUPABASE_ANON_KEY:
        try:
            import cloud_sync
            sync_started = cloud_sync.start_history_sync_thread(interval_seconds=30)
        except Exception as exc:
            print(f"Warning: Cloud history sync could not start: {exc}")

    print("=" * 60)
    print("Credit / Operations Automation System - Production Server")
    print("=" * 60)
    print(f"Starting Waitress WSGI server on {host}:{port}")
    print(f"Auth Gate: {'Enabled (Supabase)' if _config.AUTH_ENABLED else 'Disabled'}")
    print(f"Cloud History Sync: {'Active (30s interval)' if sync_started else 'Inactive'}")
    if host == "127.0.0.1":
        print("Security Mode: Localhost bound (Protected from LAN sniffing). Use --lan to open.")
    else:
        print("Security Warning: LAN access enabled (Bound to 0.0.0.0).")
    print("Press Ctrl+C to stop")
    print("=" * 60)

    from waitress import serve
    # Configured with 16 worker threads and 120s timeout to prevent queue depth accumulation
    serve(
        app,
        host=host,
        port=port,
        threads=16,
        channel_timeout=120,
        connection_limit=200,
    )


if __name__ == "__main__":
    main()

"""
Production server entry point for the Credit / Operations Automation System.

Starts the Flask application using Waitress WSGI server for production use.

Usage:
    py run_server.py
    py run_server.py --port 8080
    set PORT=8080 && py run_server.py
"""

import os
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


def main() -> None:
    """
    Start the production WSGI server.
    Reads PORT from environment variable or command-line argument.
    Defaults to 127.0.0.1 (Localhost only) for confidentiality and network security.
    Pass --lan to bind to 0.0.0.0 if network sharing is explicitly desired.
    """
    _configure_portable_environment()
    port = 5000
    host = "127.0.0.1"
    cli_port = None

    if "--lan" in sys.argv:
        host = "0.0.0.0"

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

    from web.app import create_app
    app = create_app()

    print("=" * 60)
    print("Credit / Operations Automation System - Production Server")
    print("=" * 60)
    print(f"Starting Waitress WSGI server on {host}:{port}")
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

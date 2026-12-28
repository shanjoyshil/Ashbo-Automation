"""
Web / Presentation Layer.

Flask application factory and route blueprints.
"""

import os
import logging
from urllib.parse import urlparse
from flask import Flask, jsonify, request, render_template
from werkzeug.middleware.proxy_fix import ProxyFix
from core.config import DATA_DIR, OUTPUT_DIR
from core.security import get_or_create_secret_key, SensitiveDataFilter


def create_app() -> Flask:
    """
    Create and configure the Flask application.

    Returns:
        Configured Flask app instance.
    """
    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_host=1)
    secret_key = os.environ.get("FLASK_SECRET_KEY")
    if os.environ.get("VERCEL") and not secret_key:
        raise RuntimeError("FLASK_SECRET_KEY must be configured for Vercel deployments.")
    app.secret_key = secret_key or get_or_create_secret_key()
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.jinja_env.auto_reload = True
    app.jinja_env.cache = None
    
    # Session Cookie Security
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    
    # 500 MB max upload limit for large operational report ZIPs/CSVs/Excels
    app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024

    # Install log sanitizer
    sensitive_filter = SensitiveDataFilter()
    app.logger.addFilter(sensitive_filter)
    logging.getLogger().addFilter(sensitive_filter)

    @app.template_filter("format_display_date")
    def _format_display_date(value):
        if not value:
            return ""
        try:
            from datetime import datetime
            dt = datetime.fromisoformat(value)
            return f"{dt.strftime('%d %b %Y')} {dt.strftime('%I:%M %p').lstrip('0')}"
        except Exception:
            return value

    from web.routes.dashboard import dashboard_bp
    from web.routes.credit_limit import credit_limit_bp
    from web.routes.ir_evening import ir_evening_bp
    from web.routes.ir_unbill import ir_unbill_bp
    from web.routes.ir_status import ir_status_bp
    from web.routes.files import files_bp
    from web.routes.source_files import source_files_bp
    from web.routes.reports_engine import reports_engine_bp
    from web.routes.database import database_bp
    from web.routes.payment import payment_bp

    app.register_blueprint(dashboard_bp)
    app.register_blueprint(credit_limit_bp)
    app.register_blueprint(ir_evening_bp)
    app.register_blueprint(ir_unbill_bp)
    app.register_blueprint(ir_status_bp)
    app.register_blueprint(files_bp)
    app.register_blueprint(source_files_bp)
    app.register_blueprint(reports_engine_bp)
    app.register_blueprint(database_bp)
    app.register_blueprint(payment_bp)

    @app.route("/", methods=["GET"])
    def entry_portal():
        return render_template("entry_portal.html")

    @app.route("/api/rules-studio/auth-status", methods=["GET"])
    def root_rules_studio_auth_status():
        from web.routes.reports_engine import rules_studio_auth_status
        return rules_studio_auth_status()

    @app.route("/api/rules-studio/verify-password", methods=["POST"])
    def root_rules_studio_verify_pwd():
        from web.routes.reports_engine import rules_studio_verify_pwd
        return rules_studio_verify_pwd()

    @app.route("/api/rules-studio/lock", methods=["POST"])
    def root_rules_studio_lock():
        from web.routes.reports_engine import rules_studio_lock
        return rules_studio_lock()

    @app.route("/api/rules-studio/set-password", methods=["POST"])
    def root_rules_studio_set_password():
        from web.routes.reports_engine import rules_studio_change_pwd
        return rules_studio_change_pwd()

    @app.route("/health", methods=["GET"])
    def health_check():
        """Lightweight liveness/readiness endpoint for startup probes and monitoring."""
        data_ok = DATA_DIR.exists() or True
        try:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            storage_ok = OUTPUT_DIR.is_dir()
        except OSError:
            storage_ok = False
        status_code = 200 if (data_ok and storage_ok) else 503
        return jsonify({
            "status": "ok" if status_code == 200 else "degraded",
            "storage_ready": storage_ok,
        }), status_code

    @app.route("/ready", methods=["GET"])
    def readiness_check():
        """Deep readiness check verifying storage directory and SQLite WAL state DB."""
        try:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            storage_ok = OUTPUT_DIR.is_dir()
        except OSError:
            storage_ok = False
        db_ok = False
        try:
            from core.job_store import DEFAULT_DB_PATH, _connect, _ensure_schema
            _ensure_schema(DEFAULT_DB_PATH)
            with _connect(DEFAULT_DB_PATH) as conn:
                conn.execute("SELECT 1").fetchone()
            db_ok = True
        except Exception:
            db_ok = False
        ready = storage_ok and db_ok
        return jsonify({
            "status": "ready" if ready else "not_ready",
            "storage_ready": storage_ok,
            "db_ready": db_ok,
        }), 200 if ready else 503

    @app.before_request
    def _verify_same_origin_csrf():
        """Block cross-site state-changing requests (CSRF defense-in-depth)."""
        if request.method in ("GET", "HEAD", "OPTIONS", "TRACE"):
            return None
        if app.config.get("TESTING"):
            return None

        sec_fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sec_fetch_site == "cross-site":
            return jsonify({"success": False, "error": "Cross-site request blocked."}), 403

        origin = request.headers.get("Origin")
        if origin and origin != "null":
            if urlparse(origin).netloc != request.host:
                return jsonify({"success": False, "error": "Origin mismatch."}), 403
        elif origin == "null":
            return jsonify({"success": False, "error": "Null origin blocked."}), 403
        else:
            referer = request.headers.get("Referer")
            if referer and urlparse(referer).netloc != request.host:
                return jsonify({"success": False, "error": "Referer mismatch."}), 403
        return None

    def _wants_json_error() -> bool:
        return (
            request.is_json
            or request.path.startswith("/api/")
            or "/api/" in request.path
            or request.headers.get("X-Requested-With") == "XMLHttpRequest"
            or request.accept_mimetypes.best == "application/json"
        )

    @app.errorhandler(404)
    def handle_404(err):
        if _wants_json_error():
            return jsonify({"success": False, "error": "Resource not found."}), 404
        return "Not Found", 404

    @app.errorhandler(413)
    def handle_413(err):
        if _wants_json_error():
            return jsonify({"success": False, "error": "Uploaded file exceeds 500 MB limit."}), 413
        return "Uploaded file exceeds 500 MB limit.", 413

    @app.errorhandler(500)
    def handle_500(err):
        app.logger.exception("Unhandled internal server error")
        if _wants_json_error():
            return jsonify({"success": False, "error": "Internal server error."}), 500
        return "Internal Server Error", 500

    @app.after_request
    def _add_security_and_cache_headers(response):
        """Prevent stale browser caching and apply security response headers."""
        if not response.headers.get("Cache-Control") and (
            response.mimetype in ("text/html", "application/json")
        ):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"

        # Security Headers
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    return app

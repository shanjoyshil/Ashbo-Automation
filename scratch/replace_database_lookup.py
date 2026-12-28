from pathlib import Path

p = Path('web/routes/database.py')
s = p.read_text(encoding='utf-8')
start = s.index('@database_bp.route("/api/lookup-msisdn")')
end = s.index('@database_bp.route("/api/ir-status/download-bulk-excel"')
new_block = '''@database_bp.route("/api/lookup-msisdn")
def api_lookup_msisdn():
    """Lookup MSISDN/Account # in Central Database + mapped Current Balance fields.

    Backward-compatible legacy endpoint; the IR Status workspace has its own
    /ir-status/api/lookup-msisdn route with the same merged result.
    """
    raw_query = request.args.get("msisdn", "").strip() or request.args.get("q", "").strip()
    if not raw_query:
        return jsonify({"found": False, "error": "No MSISDN or Account # provided."}), 400
    try:
        from processes.ir_status.service import IRStatusService

        result = IRStatusService().lookup_single(raw_query)
        if not result.get("found") and "message" not in result:
            result["message"] = f"No record matching '{raw_query}' found in Central Database."
        return jsonify(result)
    except Exception as exc:
        logger.exception("Database lookup failed")
        return jsonify({"found": False, "query": raw_query, "error": str(exc)}), 500


@database_bp.route("/api/lookup-msisdns", methods=["POST"])
def api_lookup_msisdns():
    """Bulk lookup multiple MSISDNs (legacy endpoint, merged with Current Balance)."""
    data = request.get_json(silent=True) or {}
    raw_list = data.get("msisdns") or []
    if isinstance(raw_list, str):
        import re

        raw_list = [m.strip() for m in re.split(r"[,\\s\\r\\n]+", raw_list) if m.strip()]
    try:
        from processes.ir_status.service import IRStatusService

        return jsonify(IRStatusService().lookup_many(raw_list))
    except Exception as exc:
        logger.exception("Database bulk lookup failed")
        return jsonify({"success": False, "error": str(exc), "results": []}), 500


'''
s = s[:start] + new_block + s[end:]
p.write_text(s, encoding='utf-8')
print('replaced database lookup endpoints')

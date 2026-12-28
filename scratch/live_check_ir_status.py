import urllib.request
import urllib.error
import json


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


opener = urllib.request.build_opener(NoRedirect)


def fetch(path, follow=True):
    url = "http://127.0.0.1:5000" + path
    try:
        res = (urllib.request.urlopen(url, timeout=30) if follow else opener.open(url, timeout=30))
        return res.status, res.headers.get("Location"), res.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location"), e.read().decode("utf-8", "replace")


for path in ["/ir-status", "/database?tab=ir-status", "/database/ir-status", "/database"]:
    st, loc, body = fetch(path, follow=False)
    print(path, st, loc)
    if path == "/ir-status":
        print("  markers:", all(x in body for x in ["IR Status Generator", "Current Balance Report", "IR Status Field Source", "IR Service Status", "Current Balance BDT", "IR Unbilled BDT", "Credit Exposure BDT", "Initial Credit Limit", "Deposit Amount"]))
        sidebar_start = body.index('class="app-sidebar"')
        sidebar_end = body.index("</aside>")
        sidebar = body[sidebar_start:sidebar_end]
        print("  nav unbill<status:", sidebar.index(">IR Unbill<") < sidebar.index(">IR Status<"))
    if path == "/database":
        print("  removed ir status panel:", "panelIrStatus" not in body and "fieldIrService" not in body and "IR Status Generator" not in body)

st, _, body = fetch("/ir-status/api/config")
cfg = json.loads(body)
print("/ir-status/api/config", st, "fields", len(cfg.get("fields", [])), "db cols", len(cfg.get("database_columns", [])), "cb cols", len(cfg.get("current_balance_columns", [])))
st, _, body = fetch("/ir-status/api/columns")
print("/ir-status/api/columns", st, list(json.loads(body).keys()))

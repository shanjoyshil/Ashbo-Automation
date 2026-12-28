import re
from pathlib import Path

js_path = Path('web/static/js/ir_status.js')
js = js_path.read_text(encoding='utf-8')
# Replace direct legacy showToast(...) calls (not window.showToast) with page toast helper.
js_new = re.sub(r'(?<!window\.)(?<!\.)\bshowToast\(', '_irStatusToast(', js)
js_new = js_new.replace('window._irStatusToast(', 'window.showToast(')
js_path.write_text(js_new, encoding='utf-8')
print('remaining bare showToast calls:', len(re.findall(r'(?<!window\.)(?<!\.)\bshowToast\(', js_new)))

html = Path('web/templates/ir_status.html').read_text(encoding='utf-8')
ids_html = set(re.findall(r'id="([^"]+)"', html))
ids_js = set(re.findall(r"getElementById\(['\"]([^'\"]+)['\"]\)", js_new))
print('JS getElementById ids missing in HTML:', len(ids_js - ids_html))
for x in sorted(ids_js - ids_html):
    print(' ', x)

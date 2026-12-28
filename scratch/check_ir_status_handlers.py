import re
from pathlib import Path

html = Path('web/templates/ir_status.html').read_text(encoding='utf-8')
js = Path('web/static/js/ir_status.js').read_text(encoding='utf-8')

handlers = set()
for m in re.finditer(r'on(?:click|change|input|keydown|keyup|submit|paste|dragover|drop)="([^"]+)"', html):
    expr = m.group(1)
    for name in re.findall(r'\b([A-Za-z_$][\w$]*)\s*\(', expr):
        handlers.add(name)
funcs = set(re.findall(r'function\s+([A-Za-z_$][\w$]*)\s*\(', js)) | set(re.findall(r'(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:function|\()', js))
print('handlers in HTML:', sorted(handlers))
print('missing function defs:', sorted(handlers - funcs))

ids_html = set(re.findall(r'id="([^"]+)"', html))
ids_js = set(re.findall(r"getElementById\(['\"]([^'\"]+)['\"]\)", js))
print('ids missing in HTML:', sorted(ids_js - ids_html))
print('HTML ids count:', len(ids_html), 'JS ids count:', len(ids_js))
# duplicate ids in HTML
all_ids = re.findall(r'id="([^"]+)"', html)
print('duplicate HTML ids:', sorted({x for x in all_ids if all_ids.count(x) > 1}))

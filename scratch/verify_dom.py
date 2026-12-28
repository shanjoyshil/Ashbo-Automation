import urllib.request, re
dash_html = urllib.request.urlopen('http://localhost:5000/').read().decode('utf-8')
btns = re.findall(r'<button[^>]+btn-module-download[^>]+>', dash_html)
for b in btns[:3]:
    print(b)

"""Produce a self-contained offline edition with no build dependencies."""
from pathlib import Path
import base64, json, re, sys

base = Path(__file__).resolve().parents[1]
out = base.parent / '雨停之前.html'
art = {p.stem: 'data:image/svg+xml;base64,' + base64.b64encode(p.read_bytes()).decode()
       for p in sorted((base / 'art').glob('*.svg'))}
html = (base / 'index.html').read_text(encoding='utf-8')
html = html.replace('<link rel="stylesheet" href="style.css">',
                    '<style>' + (base / 'style.css').read_text(encoding='utf-8') +
                    '</style><script>window.art=' + json.dumps(art) + '</script>')
html = re.sub(r'    <a class="exit".*?</a>', '', html)
html = re.sub(r'<script src="(.*?)"></script>',
              lambda m: '<script>\n' + (base / m[1]).read_text(encoding='utf-8') + '\n</script>', html)
if '--check' in sys.argv:
    if out.read_text(encoding='utf-8') != html:
        sys.exit('单文件版需要重新生成')
else:
    out.write_text(html, encoding='utf-8')

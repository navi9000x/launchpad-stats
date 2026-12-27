#!/usr/bin/env python3
"""Builds the hidden preview pages at deploy time: copies of the live pages that read data/preview.json
(the live pads plus the pads in collector/platforms_preview.json). Not linked from the site, not indexed, never committed."""
import json
import os
import re
import sys

SITE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'site')
if not json.load(open(os.path.join(os.path.dirname(SITE), 'collector', 'platforms_preview.json')))['platforms']:
    print('No pads waiting in the preview list; no preview pages built.')
    sys.exit(0)
BANNER = ('<div style="position:sticky;top:0;z-index:99;background:#FACC15;color:#18181B;font:600 13px/1.3 Inter,system-ui,sans-serif;'
          'padding:7px 12px;text-align:center">PREVIEW. Not the live site. Includes pads that are still being checked.</div>')
for src, dst in (('index.html', 'preview.html'), ('graphics.html', 'preview-graphics.html')):
    h = open(os.path.join(SITE, src)).read()
    h = h.replace('<head>', '<head>\n<meta name="robots" content="noindex,nofollow">\n<script>window.DATA_URL="data/preview.json"</script>', 1)
    h = re.sub(r'<body([^>]*)>', lambda m: '<body' + m.group(1) + '>' + BANNER, h, count=1)
    h = h.replace('href="graphics.html"', 'href="preview-graphics.html"').replace('href="./"', 'href="preview.html"')
    open(os.path.join(SITE, dst), 'w').write(h)
    print('wrote', dst)

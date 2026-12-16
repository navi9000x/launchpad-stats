#!/usr/bin/env python3
"""Render the live share card from site/data/latest.json into site/assets/share.jpg
and point the pages' og:image at a versioned URL so X / Telegram / Discord
fetch the fresh image instead of a cached one. Runs in the workflow after the
data commit; the image itself is not committed."""
import http.server
import json
import os
import re
import socketserver
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8799


def serve():
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=ROOT, **k)  # noqa: E731
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('127.0.0.1', PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main():
    from playwright.sync_api import sync_playwright
    from PIL import Image
    httpd = serve()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={'width': 1200, 'height': 630}, device_scale_factor=2)
            pg.goto(f'http://127.0.0.1:{PORT}/tools/share-card-live.html')
            pg.wait_for_selector('body[data-ready="1"]', timeout=20000)
            pg.evaluate('document.fonts.ready')
            pg.wait_for_timeout(300)
            png = os.path.join(ROOT, 'share.tmp.png')
            pg.screenshot(path=png, clip={'x': 0, 'y': 0, 'width': 1200, 'height': 630})
            b.close()
        Image.open(png).convert('RGB').save(os.path.join(ROOT, 'site', 'assets', 'share.jpg'), quality=88, optimize=True)
        os.remove(png)
    finally:
        httpd.shutdown()
    d = json.load(open(os.path.join(ROOT, 'site', 'data', 'latest.json')))
    ver = re.sub(r'\D', '', d['generatedAt'][:13])          # YYYYMMDDHH
    for page in ('index.html', 'graphics.html'):
        path = os.path.join(ROOT, 'site', page)
        html = open(path).read()
        html = re.sub(r'assets/share\.jpg(\?v=\d+)?', f'assets/share.jpg?v={ver}', html)
        open(path, 'w').write(html)
    print('share card rendered, version', ver)


if __name__ == '__main__':
    main()

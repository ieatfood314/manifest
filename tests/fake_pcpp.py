"""A tiny stand-in for PCPartPicker, for testing the scraper without hitting the real site.

It mimics the parts of the real markup the scraper relies on:
  * /products/<category>/ renders rows client-side from the URL hash (#page=N),
    like PCPartPicker does, with tr.tr__product / td.td__name / td.td__spec /
    td.td__price and a ul.pagination.
  * /product/<id>/ has an "Add to Part List" button that adds the part to a
    cookie-backed list and redirects to /list/.
  * /list/ shows a permalink.

Run it by hand with:  python tests/fake_pcpp.py 8099
"""

from __future__ import annotations

import gzip
import html
import json
import sys
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DEMO = Path(__file__).resolve().parent.parent / "demo" / "demo_products.json.gz"
PER_PAGE = 100


def load_products(limit_per_category: int = 450) -> dict[str, list[dict]]:
    with gzip.open(DEMO, "rt", encoding="utf-8") as fh:
        data = json.load(fh)["categories"]
    out = {}
    for cat, items in data.items():
        rows = []
        for i, item in enumerate(items[:limit_per_category]):
            pid = f"{cat[:3]}{i:04d}".replace("-", "")
            rows.append({**item, "pcpp_id": pid})
        # a trailing block of unpriced products, like the real site
        for j in range(PER_PAGE * 2):
            rows.append({"pcpp_id": f"{cat[:3]}x{j:04d}".replace("-", ""), "name": f"Old {cat} {j}", "price": None, "specs": {}})
        out[cat] = rows
    return out


PRODUCTS = load_products()
LISTS: dict[str, list[str]] = {}

LIST_PAGE = """<!doctype html><html><head><title>Choose A {cat} - PCPartPicker</title></head><body>
<nav>nav</nav>
<table id="paginated_table"><tbody id="category_content"></tbody></table>
<ul class="pagination">{pages}</ul>
<script>
async function render() {{
  const m = location.hash.match(/page=(\\d+)/);
  const page = m ? m[1] : 1;
  const res = await fetch('/products/{cat}/fetch/?page=' + page);
  const data = await res.json();
  setTimeout(() => {{ document.getElementById('category_content').innerHTML = data.html; }}, 300);
}}
window.addEventListener('hashchange', render);
render();
</script></body></html>"""


def row_html(p: dict) -> str:
    specs = "".join(
        f'<td class="td__spec td__spec--{i}"><h6 class="specLabel">{html.escape(k)}</h6>{html.escape(v)}</td>'
        for i, (k, v) in enumerate(p["specs"].items(), 1)
    )
    price = f"${p['price']:,.2f}" if p.get("price") else ""
    return (
        f'<tr class="tr__product"><td class="td__checkbox"></td>'
        f'<td class="td__name"><a href="/product/{p["pcpp_id"]}/{p["pcpp_id"]}-slug">'
        f'<div class="td__imageWrapper"></div><div class="td__nameWrapper"><p>{html.escape(p["name"])}</p>'
        f'<div class="td__rating">(12)</div></div></a></td>{specs}'
        f'<td class="td__price">{price}<button class="td__add button button--small">Add</button></td></tr>'
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def _send(self, body: str, status: int = 200, ctype: str = "text/html", headers: dict | None = None):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _session(self) -> str:
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        return cookie["xsessionid"].value if "xsessionid" in cookie else ""

    def do_GET(self):
        url = urlparse(self.path)
        parts = [p for p in url.path.split("/") if p]
        if not parts:
            return self._send("<html><head><title>PCPartPicker</title></head><body><nav>home</nav></body></html>")
        if parts[0] == "products" and len(parts) >= 2:
            cat = parts[1]
            rows = PRODUCTS.get(cat)
            if rows is None:
                return self._send("not found", 404)
            if len(parts) >= 3 and parts[2] == "fetch":
                page = int(parse_qs(url.query).get("page", ["1"])[0])
                chunk = rows[(page - 1) * PER_PAGE: page * PER_PAGE]
                return self._send(json.dumps({"html": "".join(row_html(r) for r in chunk)}), ctype="application/json")
            pages = (len(rows) + PER_PAGE - 1) // PER_PAGE
            items = "".join(f'<li><a href="#page={n}">{n}</a></li>' for n in range(1, pages + 1))
            return self._send(LIST_PAGE.format(cat=cat, pages=items))
        if parts[0] == "product" and len(parts) >= 2:
            pid = parts[1]
            return self._send(
                f'<html><head><title>{pid}</title></head><body><h1>{pid}</h1>'
                f'<a class="button button--add" href="/list/add/{pid}/">Add to Part List</a></body></html>'
            )
        if parts[:2] == ["list", "add"] and len(parts) == 3:
            sid = self._session() or f"s{len(LISTS) + 1}"
            LISTS.setdefault(sid, []).append(parts[2])
            return self._send("", 302, headers={"Location": "/list/", "Set-Cookie": f"xsessionid={sid}; Path=/"})
        if parts == ["list"]:
            sid = self._session()
            items = LISTS.get(sid, [])
            link = f"http://localhost/list/{sid}abcd" if items else ""
            fake = f"https://ca.pcpartpicker.com/list/{sid}Ab12"
            return self._send(
                f'<html><head><title>System Builder</title></head><body><ul>{"".join(f"<li>{i}</li>" for i in items)}</ul>'
                f'<input id="permalink" value="{fake if items else link}"></body></html>'
            )
        return self._send("not found", 404)


def serve(port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    serve(port)
    print(f"fake PCPartPicker on http://127.0.0.1:{port}")
    threading.Event().wait()

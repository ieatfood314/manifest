"""Turn PCPartPicker product-list HTML into plain records.

The product list pages (``/products/<category>/``) render one ``tr.tr__product``
row per product. Each row has the name and product link in ``td.td__name``,
one ``td.td__spec`` cell per spec column (label in ``h6.specLabel``, value as
the remaining text) and the lowest price in ``td.td__price``.

Parsing is kept separate from the browser code so it can be tested against
saved HTML without a browser.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bs4 import BeautifulSoup

PRICE_RE = re.compile(r"(\d{1,3}(?:[,\s]\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)")
PRODUCT_HREF_RE = re.compile(r"/product/([A-Za-z0-9]+)(?:/|$)")


@dataclass
class RawProduct:
    pcpp_id: str
    name: str
    url: str
    price: float | None
    specs: dict[str, str] = field(default_factory=dict)


def parse_price(text: str | None) -> float | None:
    """Return the first money amount in ``text``, or None if there isn't one."""
    if not text:
        return None
    cleaned = text.replace("\xa0", " ")
    match = PRICE_RE.search(cleaned)
    if not match:
        return None
    number = match.group(1).replace(",", "").replace(" ", "")
    try:
        value = float(number)
    except ValueError:
        return None
    return value if value > 0 else None


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el is not None else ""


def parse_product_rows(html: str, base_url: str) -> list[RawProduct]:
    """Parse every product row on a product-list page."""
    soup = BeautifulSoup(html, "lxml")
    products: list[RawProduct] = []
    for row in soup.select("tr.tr__product"):
        name_cell = row.select_one("td.td__name")
        if name_cell is None:
            continue
        link = name_cell.select_one('a[href*="/product/"]')
        if link is None:
            continue
        href = link.get("href", "")
        id_match = PRODUCT_HREF_RE.search(href)
        if not id_match:
            continue
        pcpp_id = id_match.group(1)

        name_el = name_cell.select_one(".td__nameWrapper > p") or name_cell.select_one("p")
        name = _text(name_el) or _text(link)
        if not name:
            continue

        url = href if href.startswith("http") else base_url.rstrip("/") + "/" + href.lstrip("/")

        specs: dict[str, str] = {}
        for cell in row.select("td.td__spec"):
            label_el = cell.select_one(".specLabel")
            if label_el is None:
                continue
            label = _text(label_el)
            label_el.extract()
            specs[label] = _text(cell)

        price_cell = row.select_one("td.td__price")
        price = None
        if price_cell is not None:
            for button in price_cell.select("button, a.button"):
                button.extract()
            price = parse_price(_text(price_cell))

        products.append(RawProduct(pcpp_id=pcpp_id, name=name, url=url, price=price, specs=specs))
    return products


def parse_page_count(html: str) -> int | None:
    """Read the highest page number from the pagination widget, if present."""
    soup = BeautifulSoup(html, "lxml")
    numbers = []
    for item in soup.select("ul.pagination li"):
        text = _text(item)
        if text.isdigit():
            numbers.append(int(text))
    return max(numbers) if numbers else None


def find_list_permalink(html: str) -> str | None:
    """Find a saved part list URL (``/list/AbC123``) in a page."""
    match = re.search(r"https?://(?:[a-z]{2}\.)?pcpartpicker\.com/list/([A-Za-z0-9]{4,12})\b", html)
    if match:
        return match.group(0)
    return None

from fake_pcpp import PRODUCTS, row_html
from manifest.scraper.parse import find_list_permalink, parse_page_count, parse_price, parse_product_rows


def test_parse_price():
    assert parse_price("$1,299.99") == 1299.99
    assert parse_price("CA$ 89.50") == 89.5
    assert parse_price("£45") == 45.0
    assert parse_price("") is None
    assert parse_price("No prices available") is None


def test_parse_rows_matches_fake_markup():
    rows = PRODUCTS["video-card"][:5] + PRODUCTS["video-card"][-2:]
    html = "<table><tbody>" + "".join(row_html(r) for r in rows) + "</tbody></table>"
    parsed = parse_product_rows(html, "https://ca.pcpartpicker.com")
    assert len(parsed) == 7
    first = parsed[0]
    assert first.name == rows[0]["name"]
    assert first.price == rows[0]["price"]
    assert first.url.startswith("https://ca.pcpartpicker.com/product/")
    assert first.specs["Chipset"] == rows[0]["specs"]["Chipset"]
    assert "Add" not in str(first.price)
    assert parsed[-1].price is None


def test_page_count_and_permalink():
    html = '<ul class="pagination"><li><a>1</a></li><li><a>2</a></li><li><a>37</a></li></ul>'
    assert parse_page_count(html) == 37
    assert find_list_permalink('x <input value="https://ca.pcpartpicker.com/list/Ab3dEf"> y') == "https://ca.pcpartpicker.com/list/Ab3dEf"

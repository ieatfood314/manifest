from pathlib import Path

from manifest import ssd_sheet

FIX = Path(__file__).parent / "fixtures"


def _tiers():
    current = ssd_sheet.parse_sheet((FIX / "ssd_sheet_current.csv").read_text(), "current")
    archived = ssd_sheet.parse_sheet((FIX / "ssd_sheet_archived.csv").read_text(), "archived")
    return ssd_sheet.SheetTiers([("current", current), ("archived", archived)])


def tier(t, name):
    e = t.match(name)
    return e.tier if e else None


def test_current_sheet_categories():
    t = _tiers()
    assert tier(t, "Samsung 9100 PRO") == "S"
    assert tier(t, "Samsung 990 Pro") == "A"
    assert tier(t, "Samsung 990 Pro w/Heatsink") == "A"
    assert tier(t, "Western Digital WD_Black SN850X") == "A"
    assert tier(t, "Western Digital WD_BLACK SN7100") == "B"
    assert tier(t, "Western Digital Blue SN580") == "C"
    assert tier(t, "Crucial P3 Plus") == "C"
    assert tier(t, "Crucial P310") == "B"
    assert tier(t, "Kingston FURY Renegade") == "A"
    assert tier(t, "Kingston FURY Renegade G5") == "S"
    assert tier(t, "TEAMGROUP MP44") == "B"
    assert tier(t, "TEAMGROUP MP44L") == "C"
    assert tier(t, "TEAMGROUP NV5000") == "D"
    assert tier(t, "TEAMGROUP T-Force Z540") == "S"
    assert tier(t, "SK Hynix Platinum P51") == "S"


def test_current_sheet_wins_and_archive_fills_gaps():
    t = _tiers()
    assert t.match("Samsung 990 Pro").sheet == "current"
    assert tier(t, "Samsung 970 Evo Plus") == "B"
    assert tier(t, "Crucial P3") == "C"
    assert tier(t, "ADATA LEGEND 960 MAX") == "A"
    assert tier(t, "ADATA LEGEND 960") == "A"
    assert tier(t, "ADATA XPG SX8200 Pro") == "B"
    assert tier(t, "ADATA XPG SX6000") == "D"


def test_no_false_matches():
    t = _tiers()
    assert t.match("Samsung 980 Pro") is None
    assert t.match("Crucial T700") is None
    assert t.match("Lexar NM710") is None
    assert t.match("ADATA SU630") is None          # SATA rows are ignored
    assert t.match("Samsung 990 Pro Plus") is None  # unknown variant of a listed model
    assert t.match("TEAMGROUP T-Force Z540 Lite") is None
    assert tier(t, "Samsung 990 Pro w/Heatsink") == "A"


def test_sheet_id_parsing():
    url = "https://docs.google.com/spreadsheets/d/1B27_j9NDPU3cNlj2HKcrfpJKHkOf-Oi1DbuuQva2gT4/edit?usp=drivesdk"
    assert ssd_sheet.sheet_id(url) == "1B27_j9NDPU3cNlj2HKcrfpJKHkOf-Oi1DbuuQva2gT4"
    assert ssd_sheet.export_url(url).endswith("/export?format=csv")


def test_catalog_uses_cached_sheets(tmp_path, monkeypatch):
    import shutil
    from manifest.config import Settings
    from manifest.service import Service
    monkeypatch.setenv("MANIFEST_DATA_DIR", str(tmp_path))
    settings = Settings()
    for ref, fixture in zip(settings.ssd_sheets, ["ssd_sheet_current.csv", "ssd_sheet_archived.csv"]):
        dest = ssd_sheet.cache_path(tmp_path, ref)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(FIX / fixture, dest)
    svc = Service(settings)
    svc.load_demo()
    ssds = svc.catalog().ssds
    sheet_tiered = [s for s in ssds if s["tier_why"].startswith("NewMaxx")]
    assert sheet_tiered
    sn850x = [s for s in ssds if "SN850X" in s["name"]]
    assert sn850x and all(s["tier"] == "A" for s in sn850x)
    build = svc.generate({"budget": 1800})["build"]
    storage = next(p for p in build["parts"] if p["role"] == "Storage")
    assert "tier" in storage["note"]

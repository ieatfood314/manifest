import os
import tempfile

import pytest

from manifest.config import Settings
from manifest.engine import GenerateError, psu_size_needed
from manifest.service import Service


@pytest.fixture(scope="module")
def svc():
    tmp = tempfile.mkdtemp()
    os.environ["MANIFEST_DATA_DIR"] = tmp
    service = Service(Settings())
    service.load_demo()
    return service


def _by_role(build):
    return {p["role"]: p for p in build["parts"]}


@pytest.mark.parametrize("budget", [900, 1300, 1800, 2600, 3500])
def test_builds_fit_budget_and_are_compatible(svc, budget):
    result = svc.generate({"budget": budget})
    build = result["build"]
    assert build["total"] <= budget
    cat = svc.catalog()
    parts = _by_role(build)
    cpu = next(c for c in cat.cpus if c["pcpp_id"] == parts["CPU"]["pcpp_id"])
    board = next(b for b in cat.boards if b["pcpp_id"] == parts["Motherboard"]["pcpp_id"])
    ram = next(m for m in cat.memory if m["pcpp_id"] == parts["Memory"]["pcpp_id"])
    gpu = next(g for g in cat.gpus if g["pcpp_id"] == parts["Video Card"]["pcpp_id"])
    case = next(c for c in cat.cases if c["pcpp_id"] == parts["Case"]["pcpp_id"])
    psu = next(p for p in cat.psus if p["pcpp_id"] == parts["Power Supply"]["pcpp_id"])
    assert board["socket"] == cpu["tier"]["socket"]
    assert board["memory"] == ram["spec"]["ddr"]
    assert ram["spec"]["total_gb"] == 32
    assert (gpu["spec"]["length"] or 0) <= case["case"]["gpu_mm"]
    assert psu["spec"]["wattage"] >= psu_size_needed(cpu["tier"]["power"], gpu["tier"]["power"], svc.tiers().rules)


def test_more_budget_never_slower(svc):
    fps = [svc.generate({"budget": b, "value_tolerance": 0})["build"]["fps"] for b in (900, 1400, 2000, 3000)]
    assert fps == sorted(fps)


def test_filters(svc):
    build = svc.generate({"budget": 1800, "gpu_vendor": "amd", "cpu_vendor": "intel", "wifi": True})["build"]
    parts = _by_role(build)
    assert "Intel" in parts["CPU"]["name"]
    assert "Radeon" in parts["Video Card"]["note"]
    assert "Wi-Fi" in parts["Motherboard"]["note"]


def test_itx_and_fans(svc):
    build = svc.generate({"budget": 1600, "form_factor": "itx", "extra_fans": 3})["build"]
    parts = _by_role(build)
    assert "ITX" in parts["Motherboard"]["note"]
    assert "Case Fans" in parts


def test_pinning(svc):
    build = svc.generate({"budget": 2500, "pin_cpu": "r7600", "pin_gpu": "rx9070xt"})["build"]
    parts = _by_role(build)
    assert parts["CPU"]["name"] == "AMD Ryzen 5 7600"
    assert "9070 XT" in parts["Video Card"]["note"]


def test_budget_too_low(svc):
    with pytest.raises(GenerateError, match="cheapest complete build"):
        svc.generate({"budget": 300})


def test_psu_sizing():
    from manifest.config import settings
    from manifest.tiers import TierData
    rules = TierData.load(settings.tier_dir).rules
    assert psu_size_needed(162, 575, rules) == 1000   # 9800X3D + 5090
    assert psu_size_needed(162, 300, rules) == 750    # 9800X3D + 5070 Ti
    assert psu_size_needed(88, 145, rules) == 550

from manifest.config import settings
from manifest.normalize import normalize
from manifest.tiers import TierData, board_chipset, board_memory, cpu_token

T = TierData.load(settings.tier_dir)


def test_cpu_tokens_are_vendor_specific():
    assert cpu_token("AMD Ryzen 7 9800X3D") == "amd:9800x3d"
    assert cpu_token("Intel Core i5-14600KF") == "intel:14600kf"
    assert cpu_token("Intel Core Ultra 7 265K") == "intel:265k"
    assert cpu_token("Intel Core Ultra 5 250K Plus") == "intel:250kplus"
    assert T.match_cpu("Intel Core i5-7600") is None          # must not hit Ryzen 5 7600
    assert T.match_cpu("AMD Ryzen 5 7600")["id"] == "r7600"
    assert T.match_cpu("Intel Core i7-14700KF")["id"] == "i14700k"


def test_gpu_matching_handles_vram_variants():
    assert T.match_gpu("GeForce RTX 5060 Ti", 16)["id"] == "rtx5060ti16"
    assert T.match_gpu("GeForce RTX 5060 Ti", 8)["id"] == "rtx5060ti8"
    assert T.match_gpu("GeForce RTX 3060 12GB", 12)["id"] == "rtx3060"
    assert T.match_gpu("GeForce RTX 3060 8GB", 8) is None
    assert T.match_gpu("Radeon RX 9070 XT", 16)["id"] == "rx9070xt"
    assert T.match_gpu("Radeon RX 9070", 16)["id"] == "rx9070"
    assert T.match_gpu("GeForce RTX 4070 SUPER", 12)["id"] == "rtx4070s"


def test_psu_rules():
    assert T.match_psu("Corsair RM850x (2024)", 850, "gold")["tier"] == "A+"
    assert T.match_psu("Corsair RM850e (2023)", 850, "gold")["tier"] == "B+"
    assert T.match_psu("Corsair CX650M (2021)", 650, "bronze")["tier"] == "C+"
    assert T.match_psu("Corsair CX (2023)", 550, "bronze")["tier"] == "D"
    assert T.match_psu("Super Flower Leadex III Gold UP", 1000, "gold")["tier"] == "E"
    assert T.match_psu("Super Flower Leadex III Gold UP", 850, "gold")["tier"] == "A"
    assert T.match_psu("MSI MAG A850GL PCIE5", 850, "gold")["tier"] == "B"
    assert T.match_psu("Lian Li SP850", 850, "gold")["tier"] == "F"
    assert T.match_psu("Some Unknown PSU", 650, "gold") is None


def test_ssd_rules():
    assert T.match_ssd("Samsung 990 Pro")["tier"] == "A"
    assert T.match_ssd("Samsung 990 Pro w/Heatsink")["tier"] == "A"
    assert T.match_ssd("Samsung 9100 PRO")["tier"] == "S"
    assert T.match_ssd("Crucial P3 Plus")["tier"] == "C"
    assert T.match_ssd("Western Digital WD_BLACK SN7100")["tier"] == "B"
    assert T.match_ssd("Kingston FURY Renegade G5")["tier"] == "S"
    assert T.match_ssd("Kingston Fury Renegade")["tier"] == "A"


def test_boards():
    assert board_chipset("MSI PRO B650M-A WIFI") == "B650"
    assert board_chipset("Asus ROG STRIX B650E-E GAMING WIFI") == "B650E"
    assert board_chipset("Gigabyte X870E AORUS MASTER") == "X870E"
    assert board_chipset("ASRock B550M Pro4") == "B550"
    assert board_memory("LGA1700", "MSI PRO B760M-P DDR4") == "ddr4"
    assert board_memory("LGA1700", "MSI PRO B760M-P") == "ddr5"


def test_normalize_memory_and_storage():
    m = normalize("memory", {"Speed": "DDR5-6000", "Modules": "2 x 16GB", "CAS Latency": "30"})
    assert (m["ddr"], m["speed"], m["total_gb"], m["cas"]) == ("ddr5", 6000, 32, 30)
    s = normalize("internal-hard-drive", {"Capacity": "2 TB", "Type": "SSD", "Form Factor": "M.2-2280", "Interface": "M.2 PCIe 4.0 X4"})
    assert s["capacity_gb"] == 2000 and s["nvme"] and s["m2_2280"]

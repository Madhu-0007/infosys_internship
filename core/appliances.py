"""
core/appliances.py — Appliance classification rules and hardware specification extractors.
"""
import re
from typing import Dict, List, Tuple, Any


_APPLIANCE_TYPE_RULES: List[Tuple[str, str, List[str]]] = [
    ("Air Conditioners", "ac", ["split ac", "window ac", "inverter ac", "air conditioner", "ton ac", r"\bac\b", "1.5 ton", "1 ton", "2 ton"]),
    ("Refrigerators", "fridge", ["refrigerator", "fridge", "double door", "triple door", "single door", "frost free", "direct cool"]),
    ("Washing Machines", "washer", ["washing machine", "front load", "top load", "washer", "fully automatic", "semi automatic"]),
    ("Microwaves & Ovens", "microwave", ["microwave", "convection", "solo oven", "grill oven", "otg", "oven"]),
    ("Televisions", "tv", ["television", "smart tv", "oled tv", "qled tv", "led tv", "4k tv", "8k tv", r"\btv\b"]),
    ("Water Purifiers", "purifier", ["water purifier", "ro purifier", "uv purifier", r"\bro\b.*purifier"]),
    ("Air Purifiers", "airpur", ["air purifier", "hepa filter", "air cleaner"]),
    ("Geysers & Heaters", "heater", ["geyser", "water heater", "room heater", "storage heater", "instant heater"]),
    ("Kitchen Appliances", "kitchen", ["chimney", "mixer", "grinder", "blender", "juicer", "food processor", "induction", "kettle", "toaster", "air fryer"]),
    ("Fans & Coolers", "fan", ["ceiling fan", "table fan", "pedestal fan", "air cooler", "desert cooler", "tower fan"]),
    ("Vacuum Cleaners", "vacuum", ["vacuum cleaner", "robot vacuum", "wet dry vacuum"]),
    ("Other Appliances", "other", []),
]


def get_appliance_type(product_name: Any) -> str:
    """Classifies a home appliance product title into a clean appliance type label."""
    if not isinstance(product_name, str) or not product_name.strip():
        return "Other Appliances"
    t = re.sub(r"\s+", " ", product_name.lower()).strip()
    for label, _slug, keywords in _APPLIANCE_TYPE_RULES:
        if not keywords:
            return label
        for kw in keywords:
            if kw.startswith(r"\b"):
                if re.search(kw, t):
                    return label
            elif kw in t:
                return label
    return "Other Appliances"


def get_department_name(category: Any) -> str:
    """Classifies a category into 'Home Appliances' or 'Gadgets & Electronics'."""
    norm = str(category or "").lower().strip().replace("-", "_").replace(" ", "_")
    if norm in {"home_appliances", "appliances", "appliance"}:
        return "Home Appliances"
    return "Gadgets & Electronics"


def extract_generic_specs(title: Any, category_hint: str = "") -> Dict[str, str]:
    """
    Extracts key-value hardware/appliance specs from a product title.
    Handles appliance capacity/energy/type and mobile/laptop RAM, storage, CPU, 5G.
    """
    if not isinstance(title, str) or not title.strip():
        return {}

    t_lower = title.lower()
    specs: Dict[str, str] = {}

    # Appliance capacity & features
    cap_kg = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:kg|k\.g\.)\b", t_lower)
    cap_litres = re.search(r"\b(\d+)\s*(?:l|litres?|liters?)\b", t_lower)
    cap_ton = re.search(r"\b(\d+(?:\.\d+)?)\s*ton\b", t_lower)
    if cap_kg:
        specs["Capacity"] = f"{cap_kg.group(1)} kg"
    elif cap_litres:
        specs["Capacity"] = f"{cap_litres.group(1)} L"
    elif cap_ton:
        specs["Capacity"] = f"{cap_ton.group(1)} Ton"

    rpm = re.search(r"\b(\d{3,4})\s*rpm\b", t_lower)
    if rpm:
        specs["Speed"] = f"{rpm.group(1)} RPM"

    stars = re.search(r"\b([1-5])\s*(?:star|\*)", t_lower)
    if stars:
        specs["Energy"] = f"{stars.group(1)} Star"

    for phrase, label in [
        ("front load", "Front Load"),
        ("top load", "Top Load"),
        ("double door", "Double Door"),
        ("triple door", "Triple Door"),
        ("single door", "Single Door"),
        ("split ac", "Split AC"),
        ("window ac", "Window AC"),
        ("convection", "Convection"),
    ]:
        if phrase in t_lower:
            specs["Type"] = label
            break

    if "inverter" in t_lower:
        specs["Tech"] = "Inverter"

    # Electronics: RAM/Storage pairs first (e.g. "8 GB/256 GB SSD", "12GB + 256GB")
    pair_match = re.search(
        r"\b(4|6|8|12|16|24|32|64)\s*gb\s*(?:/|\+|,)\s*(32|64|128|256|512)\s*gb\b",
        t_lower,
    )
    pair_tb_match = re.search(
        r"\b(4|6|8|12|16|24|32|64)\s*gb\s*(?:/|\+|,)\s*(1|2|4)\s*tb\b",
        t_lower,
    )
    if pair_tb_match:
        specs["RAM"] = f"{pair_tb_match.group(1)} GB"
        specs["Storage"] = f"{pair_tb_match.group(2)} TB"
    elif pair_match:
        specs["RAM"] = f"{pair_match.group(1)} GB"
        specs["Storage"] = f"{pair_match.group(2)} GB"
    else:
        ram = re.search(r"\b(4|6|8|12|16|24|32)\s*gb\s*(?:ddr\d*|lpddr\d*x?|ram)\b", t_lower)
        if ram and "Capacity" not in specs:
            specs["RAM"] = f"{ram.group(1)} GB"

        storage_tb = re.search(r"\b(1|2|4)\s*tb\b", t_lower)
        storage_gb = re.search(r"\b(64|128|256|512)\s*gb\b", t_lower)
        if storage_tb:
            specs["Storage"] = f"{storage_tb.group(1)} TB"
        elif storage_gb and specs.get("RAM") != f"{storage_gb.group(1)} GB":
            specs["Storage"] = f"{storage_gb.group(1)} GB"

    cpu = re.search(
        r"\b(core\s*ultra\s*[579]|core\s*[3579]|i3|i5|i7|i9|ryzen\s*[3579]|m[1-4]|celeron|pentium|kompanio|snapdragon(?:\s*\w+)?)\b",
        t_lower,
    )
    if cpu:
        specs["Processor"] = re.sub(r"\s+", " ", cpu.group(1)).upper()

    if re.search(r"\b5g\b", t_lower):
        specs["Network"] = "5G"

    return specs

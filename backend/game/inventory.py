"""Read the shelf inventory and its labels.

Sources (CLAUDE.md): labels come from scripts/inventory_rules.py, shades from
data/inventory.json. Nothing here recomputes or restates a threshold; each
shade's brightness / mood / price tier is read as stored in the inventory.
"""
import importlib.util
import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RULES_FILE = ROOT / "scripts" / "inventory_rules.py"
INVENTORY_FILE = ROOT / "data" / "inventory.json"

# Condition names in SPEC 2.1 order (톤, 밝기, 분위기, 예산).
TONE = "톤"
BRIGHTNESS = "밝기"
MOOD = "분위기"
BUDGET = "예산"
CONDITIONS = (TONE, BRIGHTNESS, MOOD, BUDGET)

# Inventory stores tone as warm/cool; SPEC 2.1 and the test notes read them as 웜/쿨.
TONE_LABELS = {"warm": "웜", "cool": "쿨"}


def _load_rules():
    spec = importlib.util.spec_from_file_location("inventory_rules", RULES_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rules = _load_rules()

CONDITION_VALUES = {
    TONE: tuple(TONE_LABELS.values()),
    BRIGHTNESS: (rules.BRIGHT, rules.MEDIUM, rules.DARK),
    MOOD: (rules.VIVID, rules.CALM),
    BUDGET: (rules.LOW_PRICE, rules.MID_PRICE, rules.HIGH_PRICE),
}


@lru_cache(maxsize=1)
def load_shades():
    """Return {shade_id: shade dict} from data/inventory.json."""
    with open(INVENTORY_FILE, encoding="utf-8") as f:
        data = json.load(f)
    if data["meta"]["product_type"] != rules.PRODUCT_TYPE:
        raise ValueError(
            f"inventory product_type {data['meta']['product_type']!r} "
            f"!= {rules.PRODUCT_TYPE!r}"
        )
    return {s["shade_id"]: s for s in data["shades"]}


def shade_conditions(shade):
    """The shade's four condition values in SPEC 2.1 labels."""
    tone = shade["tone"]
    if tone not in TONE_LABELS:
        raise ValueError(f"shade {shade['shade_id']}: unknown tone {tone!r}")
    if shade["price_tier"] is None:
        raise ValueError(f"shade {shade['shade_id']}: price_tier is null")
    values = {
        TONE: TONE_LABELS[tone],
        BRIGHTNESS: shade["brightness"],
        MOOD: shade["mood"],
        BUDGET: shade["price_tier"],
    }
    for cond, value in values.items():
        if value not in CONDITION_VALUES[cond]:
            raise ValueError(f"shade {shade['shade_id']}: unknown {cond} {value!r}")
    return values

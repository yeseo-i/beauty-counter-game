"""Build the lipstick inventory (data/inventory.json) from the raw Makeup API data.

Shade cleaning and tone/season classification reuse the functions imported
from scripts/clean_products.py (Project 1, unchanged). Its main() is never
called, so data/products.json is not written.

Brightness, mood and price tiers use the approved cuts in
scripts/inventory_rules.py. Before writing, the cuts are recomputed from the
data; if any differs at two decimal places, nothing is written.

Run from the repository root:
    python3 scripts/build_inventory.py
"""
import json
import math
import sys
from pathlib import Path

import clean_products as cp
import inventory_rules as rules

ROOT = Path(__file__).resolve().parent.parent
RAW_FILE = ROOT / "data" / "raw" / "products.json"
OUTPUT_FILE = ROOT / "data" / "inventory.json"


def percentile(values, p):
    """Linear interpolation between order statistics (numpy's default method)."""
    v = sorted(values)
    k = (len(v) - 1) * p / 100
    f, c = math.floor(k), math.ceil(k)
    return v[f] if f == c else v[f] + (v[c] - v[f]) * (k - f)


def parse_price(value):
    """Return a float, or None when the price is missing or not a number."""
    if value is None:
        return None
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def brightness(lab_l):
    if lab_l >= rules.BRIGHTNESS_HIGH_CUT:
        return rules.BRIGHT
    if lab_l >= rules.BRIGHTNESS_LOW_CUT:
        return rules.MEDIUM
    return rules.DARK


def mood(lab_c):
    return rules.VIVID if lab_c >= rules.MOOD_CUT else rules.CALM


def price_tier(price):
    if not price:  # None or 0
        return None
    if price >= rules.PRICE_HIGH_CUT:
        return rules.HIGH_PRICE
    if price >= rules.PRICE_LOW_CUT:
        return rules.MID_PRICE
    return rules.LOW_PRICE


def load_lipsticks():
    if not RAW_FILE.exists():
        raise ValueError(f"{RAW_FILE} is missing.")
    try:
        products = json.loads(RAW_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{RAW_FILE} is not valid JSON: {error}")
    if not isinstance(products, list):
        raise ValueError(f"{RAW_FILE} should hold a JSON list.")
    return [p for p in products if isinstance(p, dict) and p.get("product_type") == rules.PRODUCT_TYPE]


def build_shades(products):
    shades = []
    for product in products:
        price = parse_price(product.get("price"))
        for index, color in enumerate(product.get("product_colors") or []):
            hex_value = cp.clean_hex(color.get("hex_value"))
            info, reason = cp.classify(hex_value)
            if reason:
                continue
            shades.append({
                "shade_id": f"{product.get('id')}-{index}",
                "product_id": product.get("id"),
                "brand": cp.clean_text(product.get("brand")) or cp.NO_BRAND,
                "product_name": cp.clean_text(product.get("name")),
                "shade_name": cp.clean_text(color.get("colour_name")) or cp.NO_SHADE_NAME,
                "hex": hex_value,
                "lab_l": info["lab_l"],
                "lab_c": info["lab_c"],
                "lab_h": info["lab_h"],
                "tone": info["tone"],
                "season": info["season"],
                "brightness": brightness(info["lab_l"]),
                "mood": mood(info["lab_c"]),
                "price": price,
                "currency": product.get("currency"),
                "price_tier": price_tier(price),
            })
    return shades


def check_cuts(shades):
    """Recompute every cut from the data; return a list of mismatches."""
    prices = {}
    for s in shades:
        if s["price"]:
            prices[s["product_id"]] = s["price"]
    lab_l = [s["lab_l"] for s in shades]
    lab_c = [s["lab_c"] for s in shades]
    expected = {
        "BRIGHTNESS_LOW_CUT": percentile(lab_l, rules.LOW_PERCENTILE),
        "BRIGHTNESS_HIGH_CUT": percentile(lab_l, rules.HIGH_PERCENTILE),
        "MOOD_CUT": percentile(lab_c, rules.MEDIAN_PERCENTILE),
        "PRICE_LOW_CUT": percentile(list(prices.values()), rules.LOW_PERCENTILE),
        "PRICE_HIGH_CUT": percentile(list(prices.values()), rules.HIGH_PERCENTILE),
    }
    report, mismatches = [], []
    for name, value in expected.items():
        constant = getattr(rules, name)
        ok = f"{value:.2f}" == f"{constant:.2f}"
        report.append(f"  {name}: data {value:.4f} / rules {constant:.2f} {'OK' if ok else 'MISMATCH'}")
        if not ok:
            mismatches.append(name)
    return report, mismatches


def main():
    try:
        products = load_lipsticks()
    except ValueError as error:
        print(f"FAILED: {error}", file=sys.stderr)
        sys.exit(1)

    shades = build_shades(products)
    report, mismatches = check_cuts(shades)
    print("== 기준값 재계산 검사 (소수 둘째 자리) ==")
    print("\n".join(report))
    if mismatches:
        print(f"FAILED: cuts differ from scripts/inventory_rules.py: {', '.join(mismatches)}. "
              f"{OUTPUT_FILE} was not written.", file=sys.stderr)
        sys.exit(1)

    output = {
        "meta": {
            "product_type": rules.PRODUCT_TYPE,
            "source": "data/raw/products.json",
            "cuts": {
                "brightness": [rules.BRIGHTNESS_LOW_CUT, rules.BRIGHTNESS_HIGH_CUT],
                "mood": rules.MOOD_CUT,
                "price": [rules.PRICE_LOW_CUT, rules.PRICE_HIGH_CUT],
            },
            "assumptions": [
                f"Products with no currency are treated as {rules.ASSUMED_CURRENCY}; "
                "the currency field keeps the raw value (null).",
                "No currency conversion. price_tier is null when price is 0 or missing.",
            ],
            "color_rules": "Project 1 scripts/color_rules.py (unchanged)",
        },
        "shades": shades,
    }
    OUTPUT_FILE.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    product_ids = {s["product_id"] for s in shades}
    tiers = {}
    for s in shades:
        tiers[s["product_id"]] = s["price_tier"]
    print(f"\n셰이드 {len(shades)}개, 제품 {len(product_ids)}개")
    print(f"price_tier null 셰이드 {sum(s['price_tier'] is None for s in shades)}개, "
          f"등급 있음 {sum(s['price_tier'] is not None for s in shades)}개")
    for tier in (rules.LOW_PRICE, rules.MID_PRICE, rules.HIGH_PRICE):
        print(f"{tier} 제품 {sum(t == tier for t in tiers.values())}개")
    print(f"{OUTPUT_FILE.relative_to(ROOT)} written")


if __name__ == "__main__":
    main()

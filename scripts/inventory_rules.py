# 2026-12-11 승인. 밝기는 립스틱 셰이드 L*의 33.33%/66.67% 백분위, 분위기는 C* 중앙값,
# 가격은 가격 있는 립스틱 제품의 33.33%/66.67% 백분위에서 계산한 값. 이 매장 안에서의 상대 기준이며 미용 업계 표준이 아님.
"""Approved thresholds for the lipstick inventory.

Do not change these values without the owner's approval (see CLAUDE.md).
scripts/build_inventory.py recomputes them from the data and refuses to
write the inventory if they no longer match to two decimal places.

Bin rule:
  three levels: x < low cut -> low, low cut <= x < high cut -> middle, x >= high cut -> high
  mood:         x < MOOD_CUT -> calm, x >= MOOD_CUT -> vivid
Products whose price is 0 or missing get price_tier = None.
Assumption: products with no currency are treated as USD. No currency conversion is done.
"""

PRODUCT_TYPE = "lipstick"

# Percentiles used to derive the cuts (linear interpolation between order statistics).
LOW_PERCENTILE = 33.33
HIGH_PERCENTILE = 66.67
MEDIAN_PERCENTILE = 50

# Brightness (CIE L*), lipstick shades.
BRIGHTNESS_LOW_CUT = 42.80
BRIGHTNESS_HIGH_CUT = 56.70
BRIGHT = "밝음"
MEDIUM = "중간"
DARK = "어두움"

# Mood (CIE C*), lipstick shades.
MOOD_CUT = 44.33
VIVID = "선명"
CALM = "차분"

# Price, lipstick products with price > 0, raw value without currency conversion.
PRICE_LOW_CUT = 9.00
PRICE_HIGH_CUT = 17.50
LOW_PRICE = "저가"
MID_PRICE = "중가"
HIGH_PRICE = "고가"

ASSUMED_CURRENCY = "USD"

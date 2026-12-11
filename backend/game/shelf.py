"""Build the nine-shade shelf (SPEC 6).

All draws use the "진열대" stream (SPEC 13.3), in this order:
  1. fill order of the three non-core conditions (6.4)
  2. shades inside each category (6.5), categories in a fixed order:
     correct, confusing(core), confusing(non-core, in fill order), clearly wrong
  3. display order (6.6)

"Can be filled" (2.2) is decided exactly, with the product limit (6.1) taken
into account, by a max-flow / min-cut test (see _feasible). Shade picking keeps
the shelf fillable after every pick, so a fillable shelf is always completed.
If a shelf cannot be filled, ShelfError is raised and nothing is made up.
"""
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations, permutations

from . import rng as rngmod
from .grading import CUSTOMER_TYPES
from .inventory import (
    BRIGHTNESS,
    BUDGET,
    CONDITION_VALUES,
    CONDITIONS,
    MOOD,
    TONE,
    load_shades,
    rules,
    shade_conditions,
)

EASY, MEDIUM, HARD = "쉬움", "보통", "어려움"
DIFFICULTIES = (EASY, MEDIUM, HARD)

SHELF_SIZE = 9
MAX_SHADES_PER_PRODUCT = 2  # SPEC 6.1

# SPEC 6.3: (correct, confusing, confusing that differ only in the core condition, clearly wrong)
COMPOSITION = {
    EASY: (3, 0, 0, 6),
    MEDIUM: (2, 4, 2, 3),
    HARD: (1, 8, 4, 0),
}

CORRECT = "정답"
CLEARLY_WRONG = "확실한 오답"


def confusing(condition):
    """Category name of a confusing wrong answer that differs only in `condition`."""
    return f"헷갈리는 오답({condition})"


CONFUSING = {c: confusing(c) for c in CONDITIONS}

# SPEC 6.6: store labels shown on the card.
STORE_LABELS = {
    TONE: {"웜": "웜톤", "쿨": "쿨톤"},
    BRIGHTNESS: {rules.BRIGHT: "밝은 편", rules.MEDIUM: "중간", rules.DARK: "어두운 편"},
    MOOD: {rules.VIVID: "선명", rules.CALM: "차분"},
    BUDGET: {rules.LOW_PRICE: "저가", rules.MID_PRICE: "중가", rules.HIGH_PRICE: "고가"},
}


class ShelfError(RuntimeError):
    """Raised when the shelf cannot be filled by the SPEC 6 rules."""


@dataclass(frozen=True)
class Shelf:
    shade_ids: tuple    # nine ids, in display order
    categories: dict    # {shade_id: category}
    fill_order: tuple   # non-core conditions in fill order (6.4)

    @property
    def correct_ids(self):
        return [s for s in self.shade_ids if self.categories[s] == CORRECT]


def classify(shade_conds, customer_conds):
    """SPEC 6.2: category of a shade for a customer."""
    diffs = [c for c in CONDITIONS if shade_conds[c] != customer_conds[c]]
    if not diffs:
        return CORRECT
    if len(diffs) == 1:
        return CONFUSING[diffs[0]]
    return CLEARLY_WRONG


def store_labels(shade_id):
    """SPEC 6.6 store labels for a shade."""
    conds = shade_conditions(load_shades()[shade_id])
    return {c: STORE_LABELS[c][conds[c]] for c in CONDITIONS}


def _check_type_and_difficulty(customer_type, difficulty):
    if customer_type not in CUSTOMER_TYPES:
        raise ValueError(f"unknown customer type {customer_type!r}")
    if difficulty not in DIFFICULTIES:
        raise ValueError(f"unknown difficulty {difficulty!r}")


def _draw_fill_order(rng, core):
    non_core = [c for c in CONDITIONS if c != core]
    return tuple(rng.choice(list(permutations(non_core))))


def fill_order(seed, round_no, core):
    """The round's fill order (6.4); the first draw of the "진열대" stream."""
    return _draw_fill_order(rngmod.make_rng(seed, round_no, rngmod.SHELF), core)


def requirements(difficulty, core, order):
    """{category: count} for the shelf, in the fixed picking order. Zero counts left out."""
    n_correct, n_confusing, n_core_only, n_clear = COMPOSITION[difficulty]
    req = {CORRECT: n_correct, CONFUSING[core]: n_core_only}
    rest = n_confusing - n_core_only
    # 6.4: spread the rest over the three non-core conditions as evenly as possible,
    # earlier conditions in the fill order take the remainder.
    base, extra = divmod(rest, len(order))
    for i, cond in enumerate(order):
        req[CONFUSING[cond]] = base + (1 if i < extra else 0)
    req[CLEARLY_WRONG] = n_clear
    return {cat: n for cat, n in req.items() if n > 0}


@lru_cache(maxsize=1)
def _priced_shades():
    """[(shade_id, product_id, conditions tuple)] for shades with a price tier, file order."""
    out = []
    for sid, shade in load_shades().items():
        if shade["price_tier"] is None:  # SPEC 6.1
            continue
        conds = shade_conditions(shade)
        out.append((sid, shade["product_id"], tuple(conds[c] for c in CONDITIONS)))
    return out


def _pools(customer_conds, req):
    """{category: [(shade_id, product_id)]} for the required categories, file order."""
    pools = {cat: [] for cat in req}
    for sid, pid, conds in _priced_shades():
        cat = classify(dict(zip(CONDITIONS, conds)), customer_conds)
        if cat in pools:
            pools[cat].append((sid, pid))
    return pools


def _feasible(req, counts, cap):
    """True if `req` can be met with at most cap[p] more shades from each product p.

    Max-flow / min-cut on source -> product (cap[p]) -> category (counts) -> sink (req):
    the requirement can be met iff for every set S of categories
        sum over products of min(cap[p], shades of p in S) >= sum of req over S.
    """
    cats = [c for c, n in req.items() if n > 0]
    for k in range(1, len(cats) + 1):
        for subset in combinations(cats, k):
            need = sum(req[c] for c in subset)
            have = 0
            for pid, per_cat in counts.items():
                room = cap[pid]
                if room <= 0:
                    continue
                have += min(room, sum(per_cat.get(c, 0) for c in subset))
                if have >= need:
                    break
            if have < need:
                return False
    return True


def _counts(pools):
    counts = {}
    for cat, members in pools.items():
        for _, pid in members:
            counts.setdefault(pid, {}).setdefault(cat, 0)
            counts[pid][cat] += 1
    return counts


@lru_cache(maxsize=None)
def can_fill(conditions, customer_type, difficulty, order):
    """2.2: can the whole shelf be filled for these conditions (tuple, SPEC 2.1 order)?"""
    _check_type_and_difficulty(customer_type, difficulty)
    req = requirements(difficulty, CUSTOMER_TYPES[customer_type], order)
    pools = _pools(dict(zip(CONDITIONS, conditions)), req)
    counts = _counts(pools)
    cap = {pid: MAX_SHADES_PER_PRODUCT for pid in counts}
    return _feasible(req, counts, cap)


def build_shelf(seed, round_no, customer_type, customer_conditions, difficulty):
    """Build the shelf for one round (SPEC 6). Raises ShelfError if it cannot be filled."""
    _check_type_and_difficulty(customer_type, difficulty)
    if set(customer_conditions) != set(CONDITIONS):
        raise ValueError(f"customer conditions must be exactly {CONDITIONS}")
    for cond, value in customer_conditions.items():
        if value not in CONDITION_VALUES[cond]:
            raise ValueError(f"customer {cond} value {value!r} not in {CONDITION_VALUES[cond]}")

    core = CUSTOMER_TYPES[customer_type]
    rng = rngmod.make_rng(seed, round_no, rngmod.SHELF)
    order = _draw_fill_order(rng, core)
    req = requirements(difficulty, core, order)
    pools = _pools(customer_conditions, req)
    counts = _counts(pools)
    cap = {pid: MAX_SHADES_PER_PRODUCT for pid in counts}
    if not _feasible(req, counts, cap):
        raise ShelfError(
            f"shelf cannot be filled: {customer_type}, {difficulty}, "
            f"conditions {customer_conditions}, fill order {order}"
        )

    remaining = dict(req)
    categories = {}
    for cat, need in req.items():
        candidates = list(pools[cat])
        rng.shuffle(candidates)
        for sid, pid in candidates:
            if need == 0:
                break
            # This candidate is used now or never: take it out of the pool either way.
            counts[pid][cat] -= 1
            if cap[pid] <= 0:
                continue
            cap[pid] -= 1
            remaining[cat] -= 1
            if _feasible(remaining, counts, cap):
                categories[sid] = cat
                need -= 1
            else:
                cap[pid] += 1
                remaining[cat] += 1
        if need:
            raise ShelfError(f"could not pick {need} more shade(s) for {cat}")

    shade_ids = list(categories)
    rng.shuffle(shade_ids)  # 6.6 display order
    if len(shade_ids) != SHELF_SIZE:
        raise ShelfError(f"shelf has {len(shade_ids)} shades, expected {SHELF_SIZE}")
    return Shelf(shade_ids=tuple(shade_ids), categories=categories, fill_order=order)

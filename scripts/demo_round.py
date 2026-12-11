"""Print one generated round in a readable form (customer, hidden conditions, shelf).

Run from the repository root:
    .venv/bin/python scripts/demo_round.py --seed 1 --round 1 --type "가격 민감형" --difficulty 보통
Without --type, the type is drawn as in round 1 (SPEC 11.4).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.game.customer import generate_customer  # noqa: E402
from backend.game.grading import CUSTOMER_TYPES  # noqa: E402
from backend.game.inventory import CONDITIONS, load_shades  # noqa: E402
from backend.game.shelf import CORRECT, DIFFICULTIES, build_shelf, store_labels  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--type", choices=list(CUSTOMER_TYPES), default=None)
    ap.add_argument("--difficulty", choices=DIFFICULTIES, default="보통")
    args = ap.parse_args()

    customer = generate_customer(args.seed, args.round, args.type, args.difficulty)
    shelf = build_shelf(args.seed, args.round, customer.type, customer.conditions, args.difficulty)
    shades = load_shades()

    print(f"시드 {args.seed} · {args.round}판 · 난이도 {args.difficulty}")
    print(f"손님 유형: {customer.type} (핵심 조건: {CUSTOMER_TYPES[customer.type]})")
    print(f'첫마디: "{customer.first_words}"  ← {customer.first_words_condition}')
    print("숨은 조건: " + ", ".join(f"{c} {customer.conditions[c]}" for c in CONDITIONS))
    print(f"헷갈리는 오답 채우기 순서: {' > '.join(shelf.fill_order)}")
    print()
    print(" #  셰이드 id   톤     밝기       분위기  예산   분류            브랜드 / 셰이드")
    for i, sid in enumerate(shelf.shade_ids, 1):
        lab = store_labels(sid)
        cat = shelf.categories[sid]
        mark = "★" if cat == CORRECT else " "
        s = shades[sid]
        print(f"{i:>2} {mark}{sid:<10} {lab['톤']:<5} {lab['밝기']:<8} {lab['분위기']:<5} "
              f"{lab['예산']:<4} {cat:<14} {s['brand']} / {s['shade_name']} ({s['hex']})")
    print()
    print(f"정답(★): {', '.join(shelf.correct_ids)}")


if __name__ == "__main__":
    main()

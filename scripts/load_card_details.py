import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.crawler import MAX_STRONG, MIN_STRONG
from app.db import database_target
from app.ingest import collect_card_details


def main() -> int:
    parser = argparse.ArgumentParser(description="카드에 없는 상세(능력치, 시세, 경력)를 이어서 수집한다.")
    parser.add_argument("--strong", type=int, default=1, help="강화 단계. 기본은 1강.")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="앞에서부터 이 장수만 수집한다. 생략하면 빠진 카드 전부.",
    )
    parser.add_argument("--workers", type=int, default=4, help="동시에 받을 카드 수. 기본은 4.")
    args = parser.parse_args()
    if args.strong < MIN_STRONG or args.strong > MAX_STRONG:
        print(f"강화 단계는 {MIN_STRONG}부터 {MAX_STRONG}까지입니다.", file=sys.stderr)
        return 1
    if args.workers < 1:
        print("워커는 1 이상이어야 합니다.", file=sys.stderr)
        return 1
    try:
        result = collect_card_details(args.strong, limit=args.limit, workers=args.workers)
    except Exception as exc:
        print(f"수집에 실패했습니다: {exc}", file=sys.stderr)
        return 1
    print(f"수집 {result.fetched}건")
    print(f"실패 {len(result.ability_failed)}건")
    print(f"database={database_target()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

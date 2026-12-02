import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.crawler import MAX_STRONG, MIN_STRONG, CrawlError
from app.db import database_target
from app.ingest import ingest


def main() -> int:
    parser = argparse.ArgumentParser(description="데이터센터 선수 시세를 PostgreSQL에 한 번 적재한다.")
    parser.add_argument("--name", default="", help="선수명. 비우면 데이터센터 기본 목록을 받는다.")
    parser.add_argument(
        "--strong",
        type=int,
        default=None,
        help="강화 단계 하나만 적재한다. 생략하면 1강부터 13강까지 적재한다.",
    )
    args = parser.parse_args()
    if args.strong is not None and (args.strong < MIN_STRONG or args.strong > MAX_STRONG):
        print(f"강화 단계는 {MIN_STRONG}부터 {MAX_STRONG}까지입니다.", file=sys.stderr)
        return 1
    try:
        result = ingest(args.name, args.strong)
    except CrawlError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"적재에 실패했습니다: {exc}", file=sys.stderr)
        return 1
    print(f"수집 {result.fetched}건")
    print(f"신규 {result.inserted}명")
    print(f"갱신 {result.updated}명")
    print(f"database={database_target()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.crawler import MAX_STRONG, MIN_STRONG
from app.snapshots import format_kst, public_error, register_price_watch


def main() -> int:
    parser = argparse.ArgumentParser(description="카드 한 장의 시세 알림을 등록한다.")
    parser.add_argument("--spid", type=int, required=True)
    parser.add_argument("--strong", type=int, required=True)
    args = parser.parse_args()
    if args.strong < MIN_STRONG or args.strong > MAX_STRONG:
        print(f"강화 단계는 {MIN_STRONG}부터 {MAX_STRONG}까지입니다.", file=sys.stderr)
        return 1
    try:
        result = register_price_watch(args.spid, args.strong)
    except Exception as exc:
        print(public_error(exc), file=sys.stderr)
        return 1
    print(f"spid={result.spid} strong={result.strong}")
    print(f"포인트 {result.points}건")
    print(f"다음 실행 {format_kst(result.next_run_at)} KST")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

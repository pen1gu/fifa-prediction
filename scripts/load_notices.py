import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.snapshots import format_kst, interpret_stored_notices, load_notices, public_error


def main() -> int:
    parser = argparse.ArgumentParser(description="FC 온라인 공지를 수집한다.")
    parser.add_argument("--force", action="store_true", help="다음 슬롯 전이라도 다시 받는다.")
    parser.add_argument(
        "--interpret-stored",
        action="store_true",
        help="저장된 공지만 해석하고 크롤링은 하지 않는다.",
    )
    args = parser.parse_args()
    if args.interpret_stored:
        return _interpret_stored()
    try:
        result = load_notices(force=args.force)
    except Exception as exc:
        print(public_error(exc), file=sys.stderr)
        return 1
    if result.skipped:
        print(f"다음 확인 시각 {format_kst(result.next_run_at)} KST")
        return 0
    print(f"공지 {result.fetched}건")
    print(f"다음 확인 시각 {format_kst(result.next_run_at)} KST")
    return 0


def _interpret_stored() -> int:
    try:
        saved = interpret_stored_notices()
    except Exception as exc:
        print(public_error(exc), file=sys.stderr)
        return 1
    print(f"해석 {saved}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

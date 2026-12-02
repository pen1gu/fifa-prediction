import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.snapshots import format_kst, load_talk, public_error


def main() -> int:
    parser = argparse.ArgumentParser(description="피온랩 변수를 수집한다.")
    parser.add_argument("--force", action="store_true", help="다음 슬롯 전이라도 다시 받는다.")
    args = parser.parse_args()
    try:
        result = load_talk(force=args.force)
    except Exception as exc:
        print(public_error(exc), file=sys.stderr)
        return 1
    print(f"변수 {result.fetched}건")
    print(f"다음 확인 시각 {format_kst(result.next_run_at)} KST")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

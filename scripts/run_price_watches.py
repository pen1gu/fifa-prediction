import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.snapshots import public_error, run_due_price_watches


def main() -> int:
    try:
        result = run_due_price_watches()
    except Exception as exc:
        print(public_error(exc), file=sys.stderr)
        return 1
    print(f"대상 {result.due}건")
    print(f"갱신 {result.saved}건")
    for message in result.failed:
        print(message, file=sys.stderr)
    if result.failed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

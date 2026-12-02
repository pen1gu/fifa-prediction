import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.snapshots import load_daily, public_error


def main() -> int:
    try:
        result = load_daily()
    except Exception as exc:
        print(public_error(exc), file=sys.stderr)
        return 1
    for kind in result.saved:
        print(kind)
    for message in result.failed:
        print(message, file=sys.stderr)
    if result.failed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.snapshots import load_card_meta, public_error


def main() -> int:
    try:
        seasons, cards = load_card_meta()
    except Exception as exc:
        print(public_error(exc), file=sys.stderr)
        return 1
    print(f"시즌 {seasons}건")
    print(f"카드 {cards}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

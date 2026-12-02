import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import ensure_app_user, set_user_subscribed
from app.snapshots import public_error


def main() -> int:
    parser = argparse.ArgumentParser(description="급등·급락 인앱 알림 구독 플래그를 바꾼다.")
    parser.add_argument("--user-id", type=int, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--on", action="store_true", help="구독을 켠다.")
    group.add_argument("--off", action="store_true", help="구독을 끈다.")
    args = parser.parse_args()
    if args.user_id < 1:
        print("user_id는 1 이상이어야 합니다.", file=sys.stderr)
        return 1
    try:
        ensure_app_user(args.user_id)
        set_user_subscribed(args.user_id, args.on)
    except Exception as exc:
        print(public_error(exc), file=sys.stderr)
        return 1
    state = "켬" if args.on else "끔"
    print(f"user_id={args.user_id} 구독 {state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

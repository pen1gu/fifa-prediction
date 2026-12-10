"""크롤링 결과를 앱 DB가 아닌 data/seed JSON에 갱신한다."""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        # 시드 JSON을 임시 SQLite에 올려 기존 크롤러로 갱신하고, 크롤링 테이블만 JSON으로 다시 쓴다.
        os.environ["DATABASE_URL"] = "sqlite:///" + (Path(tmp) / "refresh.sqlite3").as_posix()
        from app import db
        from app.seed import CRAWLED_TABLES, SEED_DIRECTORY, export_seed, load_seed
        from app.snapshots import load_daily, load_notices, load_talk, public_error, run_due_price_watches

        load_seed(SEED_DIRECTORY, tables=CRAWLED_TABLES)
        failed = False
        for label, step in (
            ("공지", lambda: f"{load_notices(force=True).fetched}건"),
            ("유튜버 변수", lambda: f"{load_talk(force=True).fetched}건"),
            ("시세 알림", lambda: _watches(run_due_price_watches(force=True))),
            ("데일리", lambda: _daily(load_daily())),
        ):
            try:
                print(f"{label} {step()}")
            except Exception as exc:
                failed = True
                print(f"{label} 실패: {public_error(exc)}", file=sys.stderr)
        for name, count in export_seed(SEED_DIRECTORY, tables=CRAWLED_TABLES).items():
            print(f"{name} {count}건")
        db._current_engine().dispose()
    return 1 if failed else 0


def _watches(result) -> str:
    for message in result.failed:
        print(message, file=sys.stderr)
    return f"{result.saved}/{result.due}건"


def _daily(result) -> str:
    for message in result.failed:
        print(message, file=sys.stderr)
    return f"{len(result.saved)}종"


if __name__ == "__main__":
    raise SystemExit(main())

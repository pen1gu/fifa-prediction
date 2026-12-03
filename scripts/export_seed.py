import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import database_target
from app.seed import SeedError, export_seed

_DEFAULT_DIRECTORY = Path(__file__).resolve().parents[1] / "data" / "seed"
_URL_PASSWORD = re.compile(r"(://[^:\s]+):([^@\s]+)@")


def main() -> int:
    parser = argparse.ArgumentParser(description="PostgreSQL 데이터를 테이블별 JSON 시드로 내보낸다.")
    parser.add_argument("--out", type=Path, default=_DEFAULT_DIRECTORY, help="시드 JSON을 쓸 디렉터리. 기본은 data/seed.")
    args = parser.parse_args()
    try:
        counts = export_seed(args.out)
    except SeedError as exc:
        print(_redact(str(exc)), file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"내보내기에 실패했습니다: {_redact(str(exc))}", file=sys.stderr)
        return 1
    for name, count in counts.items():
        print(f"{name} {count}건")
    print(f"database={database_target()}")
    return 0


def _redact(message: str) -> str:
    return _URL_PASSWORD.sub(r"\1:***@", message)


if __name__ == "__main__":
    raise SystemExit(main())

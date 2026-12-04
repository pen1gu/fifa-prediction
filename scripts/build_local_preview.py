"""Build a disposable SQLite preview from the committed seed data."""

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import Date, DateTime, Numeric, create_engine, insert

from app.db import Base

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "data" / "seed"
OUTPUT = ROOT / ".local" / "preview.db"


def _record(table, row):
    values = {}
    for column in table.columns:
        if column.name not in row:
            continue
        value = row[column.name]
        if value is not None and isinstance(column.type, DateTime):
            value = datetime.fromisoformat(value)
        elif value is not None and isinstance(column.type, Date):
            value = date.fromisoformat(value)
        elif value is not None and isinstance(column.type, Numeric):
            value = Decimal(str(value))
        values[column.name] = value
    return values


def main():
    OUTPUT.parent.mkdir(exist_ok=True)
    if OUTPUT.exists():
        OUTPUT.unlink()
    engine = create_engine(f"sqlite:///{OUTPUT.as_posix()}")
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        for source in sorted(SEED.glob("*.json")):
            table = Base.metadata.tables.get(source.stem)
            if table is None:
                continue
            rows = json.loads(source.read_text(encoding="utf-8"))
            if not isinstance(rows, list):
                continue
            for start in range(0, len(rows), 500):
                batch = [_record(table, row) for row in rows[start:start + 500]]
                if batch:
                    connection.execute(insert(table), batch)
            print(f"{source.stem}: {len(rows)}")
    print(f"DATABASE_URL=sqlite:///{OUTPUT.as_posix()}")


if __name__ == "__main__":
    main()

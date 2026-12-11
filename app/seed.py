import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import (
    Date,
    DateTime,
    Engine,
    Numeric,
    bindparam,
    create_engine,
    func,
    insert,
    select,
    text,
)
from sqlalchemy.orm import Session

from app.db import Base, database_url

_INSERT_CHUNK = 3000
SEED_DIRECTORY = Path(__file__).resolve().parents[1] / "data" / "seed"
# 크롤링으로 갱신해 JSON에 저장하는 테이블. 앱은 시작할 때 이 JSON을 DB에 다시 넣는다.
CRAWLED_TABLES = (
    "notices",
    "notice_schedule",
    "talk_events",
    "talk_quotes",
    "talk_schedule",
    "price_watches",
    "price_points",
    "price_judgments",
    "price_alerts",
    "alert_inbox",
    "daily_snapshots",
)


class SeedError(Exception):
    pass


def _tables(names: tuple[str, ...] | None) -> list:
    tables = list(Base.metadata.sorted_tables)
    if names is None:
        return tables
    unknown = set(names) - {table.name for table in tables}
    if unknown:
        raise SeedError(f"모르는 테이블입니다: {', '.join(sorted(unknown))}")
    return [table for table in tables if table.name in names]


def export_seed(directory: Path, tables: tuple[str, ...] | None = None) -> dict[str, int]:
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    engine = _seed_engine()
    try:
        counts: dict[str, int] = {}
        with Session(engine) as session:
            for table in _tables(tables):
                found = session.execute(select(table).order_by(*table.primary_key.columns)).mappings().all()
                payload = [_serialize_row(table, row) for row in found]
                _write_json(directory / f"{table.name}.json", payload)
                counts[table.name] = len(payload)
        return counts
    finally:
        engine.dispose()


def load_seed(directory: Path, tables: tuple[str, ...] | None = None) -> dict[str, int]:
    directory = Path(directory)
    selected = _tables(tables)
    missing = [directory / f"{table.name}.json" for table in selected if not (directory / f"{table.name}.json").is_file()]
    if missing:
        listed = ", ".join(str(path) for path in missing)
        raise SeedError(f"시드 파일이 없습니다: {listed}")
    engine = _seed_engine()
    try:
        Base.metadata.create_all(engine)
        counts: dict[str, int] = {}
        with Session(engine) as session:
            for table in selected:
                file_path = directory / f"{table.name}.json"
                file_size_mb = file_path.stat().st_size / 1024 / 1024
                
                # 큰 파일(>10MB)은 청크로 처리하여 메모리 절약
                if file_size_mb > 10:
                    total_count = 0
                    for chunk in _read_json_rows_chunked(file_path, table.name, chunk_size=1000):
                        rows = [_deserialize_row(table, item) for item in chunk]
                        _upsert_chunks(session, table, rows)
                        session.commit()
                        total_count += len(chunk)
                        del rows
                    counts[table.name] = total_count
                else:
                    json_rows = _read_json_rows(file_path, table.name)
                    rows = [_deserialize_row(table, item) for item in json_rows]
                    _upsert_chunks(session, table, rows)
                    session.commit()
                    counts[table.name] = len(json_rows)
                    del json_rows
                    del rows
                
                _sync_identity_sequences(session, table, engine)
        return counts
    finally:
        engine.dispose()


def _serialize_row(table, row) -> dict[str, object]:
    return {column.name: serialize_value(row[column.name]) for column in table.columns}


def serialize_value(value: object) -> object:
    if value is None or isinstance(value, str):
        return value
    # bool은 int의 하위 타입이라 먼저 가른다.
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    # datetime은 date의 하위 타입이라 먼저 가른다.
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (dict, list)):
        return value
    raise SeedError(f"시드로 바꿀 수 없는 값입니다: {type(value).__name__}")


def _deserialize_row(table, raw: object) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise SeedError(f"{table.name} 시드 행은 객체여야 합니다.")
    missing = [column.name for column in table.columns if column.name not in raw]
    if missing:
        joined = ", ".join(missing)
        raise SeedError(f"{table.name} 시드 행에 값이 없습니다: {joined}")
    return {column.name: deserialize_value(raw[column.name], column.type) for column in table.columns}


def deserialize_value(value: object, column_type: object) -> object:
    if value is None:
        return None
    # DateTime은 Date의 하위 타입이라 먼저 가른다.
    if isinstance(column_type, DateTime):
        if not isinstance(value, str):
            raise SeedError("날짜시간은 문자열이어야 합니다.")
        return datetime.fromisoformat(value)
    if isinstance(column_type, Date):
        if not isinstance(value, str):
            raise SeedError("날짜는 문자열이어야 합니다.")
        return date.fromisoformat(value)
    if isinstance(column_type, Numeric):
        if isinstance(value, bool) or not isinstance(value, str):
            raise SeedError("숫자는 문자열이어야 합니다.")
        return Decimal(value)
    return value


def _read_json_rows(path: Path, table_name: str) -> list:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SeedError(f"{table_name} 시드 JSON을 읽지 못했습니다.") from exc
    if not isinstance(payload, list):
        raise SeedError(f"{table_name} 시드는 행 배열이어야 합니다.")
    return payload


def _read_json_rows_chunked(path: Path, table_name: str, chunk_size: int = 1000):
    """JSON 파일을 청크 단위로 읽어서 generator로 반환 (메모리 절약)"""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SeedError(f"{table_name} 시드 JSON을 읽지 못했습니다.") from exc
    if not isinstance(payload, list):
        raise SeedError(f"{table_name} 시드는 행 배열이어야 합니다.")
    
    for i in range(0, len(payload), chunk_size):
        yield payload[i:i + chunk_size]


def _write_json(path: Path, payload: list) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def _seed_engine() -> Engine:
    from app.db import _sqlalchemy_url
    return create_engine(_sqlalchemy_url(database_url()))


def _upsert_chunks(session: Session, table, rows: list[dict[str, object]]) -> None:
    if not rows:
        return
    statement = _upsert_statement(table)
    for start in range(0, len(rows), _INSERT_CHUNK):
        session.execute(statement, rows[start : start + _INSERT_CHUNK])


def _upsert_statement(table):
    from sqlalchemy.dialects import sqlite
    
    primary_key = {column.name for column in table.primary_key.columns}
    mutable = [column for column in table.columns if column.name not in primary_key]
    
    sqlite_stmt = sqlite.insert(table).values(
        **{column.name: bindparam(column.name, type_=column.type) for column in table.columns}
    )
    
    if not mutable:
        return sqlite_stmt.on_conflict_do_nothing(index_elements=list(table.primary_key.columns))
    
    return sqlite_stmt.on_conflict_do_update(
        index_elements=list(table.primary_key.columns),
        set_={column.name: sqlite_stmt.excluded[column.name] for column in mutable},
    )


def _sync_identity_sequences(session: Session, table, engine: Engine) -> None:
    if engine.dialect.name == "postgresql":
        for column in table.columns:
            if column.identity is None and not column.autoincrement:
                continue
            max_id = session.scalar(select(func.max(column)))
            if max_id is None:
                continue
            session.execute(
                text(
                    "SELECT setval(pg_get_serial_sequence(:table_name, :column_name)::regclass, :max_id)"
                ),
                {"table_name": table.name, "column_name": column.name, "max_id": int(max_id)},
            )
        session.commit()

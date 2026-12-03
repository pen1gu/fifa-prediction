import json
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Date, DateTime, Numeric
from sqlalchemy.dialects.postgresql import JSONB

from app.seed import SeedError, deserialize_value, serialize_value, load_seed

KST = ZoneInfo("Asia/Seoul")


def test_roundtrip_datetime_keeps_timezone():
    original = datetime(2026, 12, 3, 14, 30, tzinfo=KST)
    restored = _roundtrip(original, DateTime(timezone=True))
    assert isinstance(restored, datetime)
    assert restored == original
    assert restored.tzinfo is not None
    assert restored.utcoffset() == original.utcoffset()


def test_roundtrip_date():
    original = date(2026, 12, 3)
    restored = _roundtrip(original, Date())
    assert type(restored) is date
    assert restored == original


def test_roundtrip_decimal_keeps_precision():
    original = Decimal("100.10")
    restored = _roundtrip(original, Numeric())
    assert type(restored) is Decimal
    assert restored == original
    assert restored.as_tuple() == original.as_tuple()


def test_roundtrip_none_stays_none():
    assert _roundtrip(None, DateTime(timezone=True)) is None
    assert _roundtrip(None, Date()) is None
    assert _roundtrip(None, Numeric()) is None
    assert _roundtrip(None, JSONB()) is None


def test_roundtrip_jsonb_dict():
    original = {"이름": "손흥민", "tags": [1, None, True], "nested": {"a": "b"}}
    restored = _roundtrip(original, JSONB())
    assert isinstance(restored, dict)
    assert restored == original


def test_load_seed_missing_file_raises(tmp_path, monkeypatch):
    monkeypatch.setattr("app.seed.database_url", _unexpected_database)
    with pytest.raises(SeedError, match="시드 파일"):
        load_seed(tmp_path)


def _roundtrip(value, column_type):
    encoded = json.dumps(serialize_value(value), ensure_ascii=False)
    return deserialize_value(json.loads(encoded), column_type)


def _unexpected_database() -> str:
    raise AssertionError("DB에 연결하면 안 됩니다.")

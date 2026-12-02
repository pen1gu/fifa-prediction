---
최종 수정일: 2026-11-14
근거 파일:
  - app/price_signal.py
  - tests/test_price_signal.py
  - tests/test_datacenter_collect.py
  - app/datacenter/routes.py (기존 라우트·import·SQLAlchemyError 처리)
  - app/db.py (모델·insert·_load_env_file)
날짜 출처: PowerShell의 `date +%F`는 실패. `python -c "from datetime import date; print(date.today().isoformat())"` → 2026-11-14
---

# fifa-prediction 관례 스냅샷

## 패키지 구조
- 도메인 규칙은 `app/` 루트 모듈 하나 (`app/price_signal.py`).
- HTTP는 `app/datacenter/routes.py`. 선수 동작 POST는 `/datacenter/players/{spid}/...`.
- 테스트는 `tests/test_<모듈>.py`. 라우트 동작은 `TestClient`로 같은 기능 테스트에 둔다.

## 네이밍
- 모듈·함수·테스트는 snake_case. 상수·신호 문자열은 모듈 상수 (`RISE = "상승"`).
- 비공개 헬퍼·상수는 `_` prefix.
- 라우트 핸들러는 `datacenter_*` (`datacenter_player_collect`).
- first-party import는 모듈명 오름차순. `app.db`에서는 공개 이름만 import.

## DTO·팩토리
- `@dataclass(frozen=True)`.
- DB 쓰기는 `insert(Model).values(bindparam(..., type_=Column.type))` 후 `Session.execute` + `commit`.
- JSONB는 `Mapped[list]` 또는 `Mapped[dict]`.

## 에러 처리·로깅
- 도메인 예외는 `class X(Exception): pass`. 시간대 없는 datetime은 `PriceSignalError`.
- 라우트의 `SQLAlchemyError`는 `HTTPException(status_code=503)`으로 올린다 (`from exc`).
- 로깅 호출은 이 이웃들에 없다. 주석·docstring은 규칙을 한 줄로만 남긴다.

## 테스트
- `def test_<행동>():`, 헬퍼는 `_`.
- `pytest.raises(도메인예외)`.
- 라우트는 `monkeypatch.setattr("app....", ...)` + `TestClient`.

# Render 배포 가이드

## 자동 배포 (render.yaml 사용)

1. Render Dashboard에서 "New +" → "Blueprint" 선택
2. 이 저장소 연결
3. `render.yaml` 파일이 자동으로 감지됨
4. "Apply" 클릭하여 배포

## 수동 배포

### Web Service 생성

1. **Build Command**:
   ```bash
   bash scripts/build_for_render.sh
   ```

2. **Start Command**:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port $PORT
   ```

3. **Environment Variables**:
   - `DATABASE_URL`: `sqlite:///data/app.sqlite3` (기본값 사용 가능)
   - `PYTHON_VERSION`: `3.11`

## 중요 사항

### 임시(Ephemeral) 디스크

⚠️ **Render 무료 플랜의 디스크는 임시적이므로 주의가 필요합니다**:

- **재시작/재배포 시**: SQLite 파일이 삭제되고 빌드 명령어로 재생성됩니다
- **쓰기 작업**: 알림, 감시, 크롤링 등의 쓰기 작업은 재시작 시 손실됩니다
- **권장 사용**: 읽기 위주로 사용하고, 시드 데이터는 `data/seed/*.json`에서 관리

### 메모리 제약

- Render 무료 플랜: 512MB RAM
- 시드 로드 시 최대 메모리: **~900MB** (버스트 사용)
- 빌드 시간: ~10-15초 (시드 로드 포함)

빌드가 메모리 부족으로 실패하면:
1. Starter 플랜($7/월, 512MB RAM)으로 업그레이드하거나
2. PostgreSQL을 사용하도록 전환

### PostgreSQL 사용 (선택)

SQLite 대신 PostgreSQL을 사용하려면:

1. Render에서 PostgreSQL 데이터베이스 생성
2. `DATABASE_URL` 환경 변수를 PostgreSQL 연결 문자열로 설정
3. Build Command 수정:
   ```bash
   pip install -r <(poetry export -f requirements.txt --without-hashes --extras postgresql)
   ```

## 로컬 테스트

```bash
# SQLite 파일 생성
python scripts/load_seed.py

# 앱 실행
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 메모리 사용량 측정
python scripts/measure_seed_memory.py
```

## 데이터 업데이트

1. `data/seed/*.json` 파일 업데이트
2. Git commit & push
3. Render가 자동으로 재배포 (또는 수동 배포 트리거)
4. 빌드 과정에서 새로운 SQLite 파일 생성

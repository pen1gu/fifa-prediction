#!/usr/bin/env bash
# Render 빌드 스크립트: SQLite 파일 생성

set -e

echo "=== Render 빌드 시작 ==="

# 1. 의존성 설치
echo "1. 의존성 설치..."
pip install --upgrade pip
pip install -r <(poetry export -f requirements.txt --without-hashes)

# 2. SQLite 파일 생성 (시드 데이터 로드)
echo "2. SQLite 파일 생성 중..."
python scripts/load_seed.py

# 3. 파일 크기 확인
if [ -f "data/app.sqlite3" ]; then
    SIZE=$(du -h data/app.sqlite3 | cut -f1)
    echo "✓ SQLite 파일 생성 완료: $SIZE"
else
    echo "✗ SQLite 파일 생성 실패"
    exit 1
fi

echo "=== 빌드 완료 ==="

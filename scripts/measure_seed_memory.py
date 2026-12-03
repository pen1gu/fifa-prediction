#!/usr/bin/env python3
"""시드 로드 시 메모리 사용량을 측정합니다."""
import sys
import time
import resource
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.seed import load_seed

def main() -> int:
    seed_dir = Path(__file__).resolve().parents[1] / "data" / "seed"
    
    start_time = time.time()
    start_mem = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    
    try:
        counts = load_seed(seed_dir)
    except Exception as exc:
        print(f"시드 로드 실패: {exc}", file=sys.stderr)
        return 1
    
    end_time = time.time()
    end_mem = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    
    total_rows = sum(counts.values())
    elapsed = end_time - start_time
    
    # Linux에서 ru_maxrss는 KB 단위
    peak_mem_kb = end_mem
    peak_mem_mb = peak_mem_kb / 1024
    
    print(f"총 행 수: {total_rows:,}")
    print(f"로드 시간: {elapsed:.2f}초")
    print(f"최대 메모리 사용량: {peak_mem_mb:.1f} MB ({peak_mem_kb:,} KB)")
    
    sqlite_path = Path(__file__).resolve().parents[1] / "data" / "app.sqlite3"
    if sqlite_path.exists():
        size_mb = sqlite_path.stat().st_size / 1024 / 1024
        print(f"SQLite 파일 크기: {size_mb:.1f} MB")
    
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

# FC Insight

FC 온라인 데이터센터와 스쿼드 구매 점검을 제공하는 FastAPI 앱입니다.

## 로컬 실행

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

- 데일리: `/datacenter/daily/dailysquad`
- 스쿼드 구매 점검: `/datacenter/squad-purchase`

스쿼드 구매 점검은 넥슨 스쿼드메이커의 공개 피드 ID를 받아 선발 선수의 현재가를 조회합니다. 공식 데이터센터 시세 그래프의 최근 7개 관측값으로 가격 위치와 변화율을 계산합니다. 시세를 읽지 못하거나 비교 값이 부족하면 `판단 보류`로 표시합니다. `1~3일 관망`은 구매를 재검토할 기간을 뜻하며 미래 가격을 예측하지 않습니다.

## 테스트

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

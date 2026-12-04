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

PostgreSQL이 없는 PC에서는 저장소에 포함된 시드 데이터로 로컬 미리보기를 만들 수 있습니다. 이 데이터는 수집 당시의 샘플이며 실시간 데이터가 아닙니다.

```powershell
.\.venv\Scripts\python.exe -m scripts.build_local_preview
$env:DATABASE_URL = 'sqlite:///' + (Resolve-Path '.local/preview.db').Path.Replace('\','/')
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

미리보기 DB는 `.local/preview.db`에 생성되며 Git에 포함되지 않습니다. 일반 서버 환경에서는 기존 PostgreSQL 설정을 사용합니다.

스쿼드 구매 점검은 넥슨 스쿼드메이커의 공개 피드 ID를 받아 선발 선수의 현재가를 조회합니다. 공식 데이터센터 시세 그래프의 최근 7개 관측값으로 가격 위치와 변화율을 계산합니다. 시세를 읽지 못하거나 비교 값이 부족하면 `판단 보류`로 표시합니다. `1~3일 관망`은 구매를 재검토할 기간을 뜻하며 미래 가격을 예측하지 않습니다.

## 스쿼드 구매 에이전트

`/datacenter/squad-purchase`에서 피드 ID와 선택적 예산·구매 기한을 입력하면 고유한 계획 링크가 생성됩니다. 에이전트는 선발 선수의 시세를 점검하고, 선수명이 일치하는 최근 공식 공지와 유튜버 발언을 근거로 표시합니다. 계획 링크에서 수동 재점검할 수 있습니다. 판단이 `지금 검토`로 바뀌거나 총 기준가가 예산 이내로 내려오면 계획 화면에 알림이 쌓입니다. 링크를 아는 사람이 계획을 볼 수 있으므로 공유 시 주의하세요.

계획 화면에서 이미 보유한 선수를 표시하고 추적할 유튜버를 선택할 수 있습니다. 최근 7일 이내에 해당 선수명이 직접 언급된 발언만 연결하며, 발언이 하락 방향이면 관심 선수는 `구매 관망`, 보유 선수는 `보유 재검토`로 표시합니다. 상승 방향의 발언은 최근 가격이 낮은 구간인 경우에만 `구매 검토`로 연결합니다. 관련 공식 공지는 원문 확인 알림을 만들지만 시세 방향을 임의로 단정하지 않습니다. 발언 방향이 엇갈리면 판단을 보류합니다. 새 근거나 판단 변화는 계획 화면에 남습니다. 계획 페이지가 열려 있으면 1분마다 점검 시각을 확인하고, 시각이 지나면 새 시세를 조회합니다. 브라우저 알림을 허용하면 **계획 페이지가 열린 동안** 새 알림을 표시합니다. 페이지를 닫은 상태의 푸시·이메일·문자 알림은 아직 제공하지 않습니다.

자동 재점검은 웹 서버만 실행한다고 작동하지 않습니다. 서버의 예약 작업에서 아래 명령을 1시간 간격으로 실행해야 합니다. 작업은 각 계획의 다음 확인 시각이 지난 경우에만 조회하며, 기본 간격은 24시간, 구매 기한이 하루 이내면 6시간입니다. 알림은 현재 사이트 안에서만 표시합니다.

```powershell
.\.venv\Scripts\python.exe -m scripts.run_squad_agents
```

## 테스트

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

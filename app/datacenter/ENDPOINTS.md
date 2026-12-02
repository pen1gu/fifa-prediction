# FC Online datacenter — 선수 검색 AJAX (스파이크)

출처: `https://fconline.nexon.com/Scripts/datacenter/datacenter.js` 및 공식 `/datacenter` HTML.

## 목록

| 클라이언트 | HTTP | 경로 | 비고 |
|-----------|------|------|------|
| `DataCenter.GetPlayerList` | POST | `/datacenter/PlayerList` | `#form1` serialize + `n4PageNo=1` |
| `DataCenter.GetPlayerSubList` | POST | `/datacenter/PlayerSubList` | 동일 선수 접기/펼치기 |
| `DataCenter.GetPlayerPreview` | POST | `/datacenter/PlayerPreView` | spid, n1strong, n1Grow, n1TeamColor |
| `DataCenter.GetPlayerCompare` | POST | `/datacenter/PlayerVs` | spid1/2, 강화, Grow, TeamColor |
| `DataCenter.SetPlayerFavorit` | GET JSON | `/datacenter/SetPlayerFavorit` | spid, type, n1strong |
| `DataCenter.GetPlayerDetail` | GET (nav) | `/DataCenter/PlayerInfo` | `hidParam` + spid + n1Strong (query) |
| `DataCenter.GetPlayerGrow` | GET (nav) | `/DataCenter/PlayerGrow` | query string |

## hidParam

- `#hidParam` hidden input: 검색·상세검색 폼(`#form1`) 직렬화 스냅샷. 카드 상세/강화부스트 링크에 query로 붙음.

## 기타 datacenter.js POST/GET (allowlist 후보)

`/datacenter/PlayerStat`, `PlayerAbility`, `PlayerGrowCal`, `PlayerPreView`, `PlayerSubList`, `SetPlayerAssessment`, …

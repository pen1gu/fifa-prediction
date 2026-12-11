import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import parse_qs, urljoin, urlparse, urlunparse
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

from app.datacenter.nexon_proxy import DEFAULT_REFERER, DEFAULT_USER_AGENT, NEXON_ORIGIN

PLAYERS_ACTION_CDN_BASE = "https://fco.dn.nexoncdn.co.kr/live/externalAssets/common/"
PLAYER_NOT_FOUND_URL = PLAYERS_ACTION_CDN_BASE + "players/not_found.png"
_BP_UNITS = {"조": 10**12, "억": 10**8, "만": 10**4}
_BP_TOKEN = re.compile(r"([0-9][0-9,]*)\s*(조|억|만)?")

PLAYER_LIST_URL = f"{NEXON_ORIGIN}/datacenter/PlayerList"
PLAYER_ABILITY_URL = f"{NEXON_ORIGIN}/datacenter/PlayerAbility"
PLAYER_PRICE_URL = f"{NEXON_ORIGIN}/datacenter/PlayerPriceGraph"
PLAYER_INFO_URL = f"{NEXON_ORIGIN}/DataCenter/PlayerInfo"
SEASON_META_URL = "https://open.api.nexon.com/static/fconline/meta/seasonid.json"
SPID_META_URL = "https://open.api.nexon.com/static/fconline/meta/spid.json"
NOTICE_LIST_URL = f"{NEXON_ORIGIN}/news/notice/list"
TALK_PAGE_URL = "https://fconlab.com/players/talk"
MATCH_RECORD_URL = f"{NEXON_ORIGIN}/Datacenter/GetMatchRecord"
DAILY_KINDS = ("dailysquad", "dailyrecord", "dailytrade", "dailyrank")
DAILY_PAGE_URLS = {kind: f"{NEXON_ORIGIN}/datacenter/{kind}" for kind in DAILY_KINDS}
_KST = ZoneInfo("Asia/Seoul")
_PAGE_HEADERS = {
    "User-Agent": DEFAULT_USER_AGENT,
    "Accept-Language": "ko-KR,ko;q=0.9",
    "Referer": f"{NEXON_ORIGIN}/",
}
_SNAPSHOT_DATE = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})")
_MONTH_DAY = re.compile(r"(\d{1,2})\.(\d{1,2})")
_INDEX_SPAN = re.compile(r"시장\s*지수\s*(\d{1,2}\.\d{1,2})\s*→\s*(\d{1,2}\.\d{1,2})")
_INDEX_PCT = re.compile(r"([+-]\d+(?:\.\d+)?)\s*%")
_PIN_TITLE = re.compile(r"(\d{1,2}\.\d{1,2})\s*:\s*(.+)$")
_TALK_DATE_WINDOW = 60
_NOTICE_SN = re.compile(r"^\d+$")
_PLAYER_REF = re.compile(r"spid=(\d+)", re.I)
_PLAYER_STRONG = re.compile(r"n1Strong=(\d+)", re.I)
_MATCH_RECORD_FIELDS = (
    ("avggoaltot", "평균 골 수"),
    ("avgshoottot", "평균 슛 수"),
    ("avgeffshoottot", "평균 유효 슛 수"),
    ("avggoalpenaltykick", "평균 페널티킥 골 수"),
    ("avggoalfreekick", "평균 프리킥 골 수"),
    ("avgshootinpenalty", "평균 패널티 안쪽 슛 수"),
    ("avggoalinpenalty", "평균 패널티 안쪽 골 수"),
    ("avgshootoutpenalty", "평균 패널티 바깥쪽 슛 수"),
    ("avggoaloutpenalty", "평균 패널티 바깥쪽 골 수"),
    ("middleshoot", "중거리 슛 성공률"),
    ("outpenaltygoalratio", "중거리 골 비율"),
    ("avggoalheading", "평균 헤더 골 수"),
    ("goalheadingratio", "헤더 골 비율"),
    ("avgpasstry", "평균 패스 시도"),
    ("avgpasssuccess", "평균 패스 성공"),
    ("passsuccessratio", "평균 패스 성공율"),
    ("avgowngoal", "평균 자책 골 수"),
    ("avgdribble", "평균 드리블 수"),
    ("avgtacklesuccess", "평균 태클 성공 수"),
    ("avgtackletry", "평균 태클 시도 수"),
    ("avgblocksuccess", "평균 차단 성공 수"),
    ("avgblocktry", "평균 차단 시도 수"),
    ("avgfoul", "평균 파울 수"),
    ("avgshootfreekick", "평균 프리킥 슛 수"),
    ("avgshootpenaltykick", "평균 패널티킥 슛 수"),
    ("avgshootheading", "평균 헤딩 슛 수"),
    ("avgshortpasstry", "평균 숏패스 시도 수"),
    ("avgshortpasssuccess", "평균 숏패스 성공 수"),
    ("avglobpasstry", "평균 롱패스 시도 수"),
    ("avglobpasssuccess", "평균 롱패스 성공 수"),
    ("avgdrivengroundpasstry", "평균 드라이브 땅볼패스 시도 수"),
    ("avgdrivengroundpasssuccess", "평균 드라이브 땅볼패스 성공 수"),
    ("avgthroughpasstry", "평균 스루패스 시도 수"),
    ("avgthroughpasssuccess", "평균 스루패스 성공 수"),
    ("avglobbedthroughpasstry", "평균 로빙스루패스 시도 수"),
    ("avglobbedthroughpasssuccess", "평균 로빙스루패스 성공 수"),
    ("avgcornerkick", "평균 코너킥 수"),
    ("avgycards", "평균 옐로우 카드 수"),
    ("avgrcards", "평균 레드 카드 수"),
    ("avginjury", "평균 부상 수"),
    ("avgoffsidecnt", "평균 오프사이드 수"),
    ("avgavgrating", "평균 평점"),
)
MIN_STRONG = 0
MAX_STRONG = 13
SUMMARY_LABELS = ("스피드", "슛", "패스", "드리블", "수비", "피지컬")
GK_SUMMARY_LABELS = ("다이빙", "핸들링", "킥", "반응속도", "스피드", "위치선정")
_POSITION_CODES = (
    "st",
    "lw",
    "cf",
    "rw",
    "cam",
    "lm",
    "cm",
    "rm",
    "cdm",
    "lwb",
    "cb",
    "rwb",
    "lb",
    "sw",
    "rb",
    "gk",
)
_RANKER_UNAVAILABLE = "랭커 정보를 불러올 수 없습니다"
_DATACENTER_HEADERS = {
    "User-Agent": DEFAULT_USER_AGENT,
    "Referer": DEFAULT_REFERER,
    "X-Requested-With": "XMLHttpRequest",
}
_TOTAL_LABEL = "총 능력치"
_ALL_POSITIONS_TAB = 99
_COMPARE_CALL = re.compile(
    r"GetPlayerCompareForDetail\(\s*'?(\d+)'?\s*,\s*'?(\d+)'?"
)
_JSON1_ARRAYS = re.compile(
    r'var\s+json1\s*=\s*\{.*?"time"\s*:\s*\[(.*?)\]\s*,\s*"value"\s*:\s*\[(.*?)\]',
    re.S,
)
_QUOTED = re.compile(r'"([^"]*)"')
_PRICE_INT = re.compile(r"-?\d+")
_ADAP_CLASS = re.compile(r"adap\d+")
_GROW_ARG = re.compile(
    r"GetPlayerAbility\(\s*'?\d+'?\s*,\s*'?\d+'?\s*,\s*'?(\d+)'?"
)
_TEAM_COLOR_PLACEHOLDERS = {"소속 팀컬러", "관계 팀컬러", "강화 팀컬러"}
_LIVE_NUMBER = {
    "current": re.compile(r"(?:^|\n)현재(?!가)\s*[:：]?\s*([0-9][0-9,]*)"),
    "high": re.compile(r"(?:^|\n)최고\s*[:：]?\s*([0-9][0-9,]*)"),
    "low": re.compile(r"(?:^|\n)최저\s*[:：]?\s*([0-9][0-9,]*)"),
}
_STAT_GROUPS: dict[str, tuple[str, ...]] = {
    "스피드": ("속력", "가속력"),
    "슛": ("골 결정력", "슛 파워", "중거리 슛", "위치 선정", "발리슛", "페널티 킥"),
    "패스": ("짧은 패스", "시야", "크로스", "긴 패스", "프리킥", "커브"),
    "드리블": ("드리블", "볼 컨트롤", "민첩성", "밸런스", "반응 속도"),
    "수비": ("대인 수비", "태클", "가로채기", "헤더", "슬라이딩 태클"),
    "피지컬": ("몸싸움", "스태미너", "적극성", "점프", "침착성"),
    "GK": ("GK 다이빙", "GK 핸들링", "GK 킥", "GK 반응속도", "GK 위치 선정"),
}
_STAT_TO_GROUP = {stat: group for group, stats in _STAT_GROUPS.items() for stat in stats}
_GROUP_ORDER = tuple(_STAT_GROUPS)
_TAB_ID = re.compile(r"fn_PositionTabChagePlayerInfo\(\s*this\s*,\s*(\d+)\s*\)")
_WHITESPACE = re.compile(r"\s+")
_LOGO_MARKERS = ("logo_fo4", "logo_nexon", "logo_ea")


class CrawlError(Exception):
    pass


@dataclass(frozen=True)
class PlayerCard:
    spid: int
    name: str
    season: str | None
    strong: int
    price: int | None
    photo_url: str | None
    card_meta: dict | None = None


def fetch_player_list(name: str, strong: int = 1) -> str:
    _validate_strong(strong)
    try:
        response = httpx.post(
            PLAYER_LIST_URL,
            data={
                "strPlayerName": name,
                "n1Strong": str(strong),
                "n4PageNo": "1",
            },
            headers=_DATACENTER_HEADERS,
            timeout=30.0,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise CrawlError("데이터센터 선수 목록을 가져오지 못했습니다.") from exc
    return response.text


def parse_player_list(html: str, strong: int | None = None) -> list[PlayerCard]:
    grades = [strong] if strong is not None else list(range(1, MAX_STRONG + 1))
    for grade in grades:
        _validate_strong(grade)
    soup = BeautifulSoup(html, "html.parser")
    cards: list[PlayerCard] = []
    for unit in soup.select("div[id^=area_playerunit_]"):
        raw_id = unit.get("id", "")
        spid_text = raw_id.removeprefix("area_playerunit_")
        if not spid_text.isdigit():
            raise CrawlError(f"선수 카드 id를 읽지 못했습니다: {raw_id}")
        name_node = unit.select_one(".info_top .name")
        name = name_node.get_text(strip=True) if name_node else ""
        if not name:
            raise CrawlError(f"spid {spid_text} 선수명이 없습니다.")
        season = _season_code(unit)
        spid = int(spid_text)
        photo_url = _player_photo_url(unit)
        meta = parse_card_meta(unit)
        for grade in grades:
            cards.append(
                PlayerCard(
                    spid=spid,
                    name=name,
                    season=season,
                    strong=grade,
                    price=_base_price(unit, grade),
                    photo_url=photo_url,
                    card_meta=meta,
                )
            )
    return cards


def parse_card_meta(unit) -> dict:
    positions: list[dict[str, str]] = []
    for pos in unit.select(".info_middle .position.fw"):
        label = pos.select_one(".txt")
        ovr_node = pos.select_one("[class^=skillData]")
        positions.append(
            {
                "pos": label.get_text(strip=True) if label else "",
                "ovr": ovr_node.get_text(strip=True) if ovr_node else "",
            }
        )
    foot_node = unit.select_one(".info_middle .foot")
    foot = foot_node.get_text(strip=True) if foot_node else None
    stat_cells = unit.select(".tr > .td.td_ar")
    salary = stat_cells[0].get_text(strip=True) if len(stat_cells) > 0 else None
    base_ovr = stat_cells[1].get_text(strip=True) if len(stat_cells) > 1 else None
    score_node = unit.select_one(".td_ar_score span")
    rating = score_node.get_text(" ", strip=True) if score_node else None
    season_img = None
    season_el = unit.select_one(".season img")
    if season_el and season_el.get("src"):
        season_img = season_el["src"]
    bp_by_strong: dict[str, int | None] = {}
    for grade in range(0, MAX_STRONG + 1):
        node = unit.select_one(f".span_bp{grade}")
        if node is None:
            continue
        raw = (node.get("alt") or node.get("title") or "").replace(",", "").strip()
        bp_by_strong[str(grade)] = int(raw) if raw.isdigit() else None
    return {
        "positions": positions,
        "foot": foot,
        "salary": salary,
        "base_ovr": base_ovr,
        "rating": rating,
        "season_img": season_img,
        "bp_by_strong": bp_by_strong,
    }


def player_action_photo_url(spid: int) -> str:
    return f"{PLAYERS_ACTION_CDN_BASE}playersAction/p{spid}.png"


def player_face_photo_url(spid: int) -> str:
    # 액션 이미지가 없는 카드는 spid 뒤 여섯 자리 선수 번호의 기본 얼굴로 넘어간다.
    return f"{PLAYERS_ACTION_CDN_BASE}players/p{spid % 1000000}.png"


def parse_bp_text(text: object) -> int | None:
    """'16억 4,000만' 같은 BP 표기를 정수로 바꾼다. 읽지 못하면 None."""
    if not isinstance(text, str):
        return None
    total = 0
    found = False
    for number, unit in _BP_TOKEN.findall(text):
        total += int(number.replace(",", "")) * _BP_UNITS.get(unit, 1)
        found = True
    return total if found and total > 0 else None


def _player_photo_url(unit) -> str | None:
    for image in unit.select('img[src*="playersAction"]'):
        src = (image.get("src") or "").strip()
        if not src:
            continue
        absolute = urljoin(PLAYERS_ACTION_CDN_BASE, src)
        normalized = _normalize_photo_url(absolute)
        if normalized is not None:
            return normalized
    return None


def _normalize_photo_url(url: str) -> str | None:
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return None
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))


def _season_code(unit) -> str | None:
    image = unit.select_one(".season img")
    if image is None:
        return None
    return _season_from_src(image.get("src") or "")


def _season_from_src(src: str) -> str | None:
    filename = src.split("?")[0].rstrip("/").split("/")[-1]
    if not filename:
        return None
    if "." in filename:
        filename = filename.rsplit(".", 1)[0]
    return filename or None


def _base_price(unit, strong: int) -> int | None:
    # .pay 는 주급이다. 강화 단계 기준가는 span_bpN 의 alt 에 있다.
    node = unit.select_one(f".span_bp{strong}")
    if node is None:
        return None
    raw = (node.get("alt") or node.get("title") or "").replace(",", "").strip()
    if not raw.isdigit():
        return None
    return int(raw)


def _validate_strong(strong: int) -> None:
    if strong < MIN_STRONG or strong > MAX_STRONG:
        raise CrawlError(f"강화 단계는 {MIN_STRONG}부터 {MAX_STRONG}까지입니다.")


def fetch_player_ability(spid: int, strong: int) -> str:
    _validate_strong(strong)
    try:
        response = httpx.post(
            PLAYER_ABILITY_URL,
            data={
                "spid": str(spid),
                "n1Strong": str(strong),
                "n1Grow": "0",
                "n4TeamColorId": "0",
                "n4TeamColorLv": "0",
                "n4TeamColorId_Enhance": "0",
                "n4TeamColorLv_Enhance": "0",
                "n4TeamColorId_Feature": "0",
                "n1Change": "0",
                "strPlayerImg": "",
            },
            headers=_DATACENTER_HEADERS,
            timeout=30.0,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise CrawlError("데이터센터 선수 능력치를 가져오지 못했습니다.") from exc
    return response.text


def fetch_player_card_images(spid: int, strong: int) -> str:
    _validate_strong(strong)
    try:
        response = httpx.post(
            PLAYER_ABILITY_URL,
            data={
                "spid": str(spid),
                "n1Strong": str(strong),
                "n1Grow": "0",
                "n4TeamColorId": "0",
            },
            headers=_DATACENTER_HEADERS,
            timeout=30.0,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise CrawlError("선수 카드 이미지를 가져오지 못했습니다.") from exc
    return response.text


def fetch_player_price(spid: int, strong: int) -> str:
    _validate_strong(strong)
    try:
        response = httpx.post(
            PLAYER_PRICE_URL,
            data={
                "spid": str(spid),
                # 시세 API는 강화 파라미터 이름이 n1strong 이다.
                "n1strong": str(strong),
            },
            headers=_DATACENTER_HEADERS,
            timeout=30.0,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise CrawlError("데이터센터 선수 시세를 가져오지 못했습니다.") from exc
    return response.text


def fetch_player_info(spid: int, strong: int) -> str:
    _validate_strong(strong)
    try:
        response = httpx.get(
            PLAYER_INFO_URL,
            params={"spid": str(spid), "n1Strong": str(strong)},
            headers=_DATACENTER_HEADERS,
            timeout=30.0,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise CrawlError("데이터센터 선수 정보를 가져오지 못했습니다.") from exc
    return response.text


def parse_player_ability(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    summary, total = _parse_summary(soup)
    abilities = _parse_abilities(soup)
    return {
        "profile": _parse_profile(soup),
        "summary": summary,
        "total": total,
        "abilities": abilities,
        "position_ovr": _parse_position_ovr(soup),
        "team_colors": _parse_team_colors(soup),
        "adaptations": _parse_adaptations(soup),
        "compare_spids": _parse_compare_spids(soup),
        "compare": _parse_compare(soup),
    }


def parse_ability_image_urls(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    return _cdn_image_urls(soup)


def parse_player_price(html: str) -> dict:
    match = _JSON1_ARRAYS.search(html)
    if match is None:
        raise CrawlError("시세 그래프를 읽지 못했습니다.")
    labels = _QUOTED.findall(match.group(1))
    raw_values = _QUOTED.findall(match.group(2))
    if len(labels) != len(raw_values):
        raise CrawlError("시세 그래프 길이가 다릅니다.")
    points = []
    for label, raw in zip(labels, raw_values, strict=True):
        number = raw.replace(",", "").strip()
        if _PRICE_INT.fullmatch(number) is None:
            raise CrawlError("시세 그래프 값을 읽지 못했습니다.")
        points.append({"label": label, "value": int(number)})
    return {"current_text": _current_price_text(html), "points": points}


def parse_player_info(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    career = _parse_career(soup)
    return {
        "career": career,
        "club_career": career,
        "live": _parse_live(soup),
        "ranker": _parse_ranker(soup),
    }


def _parse_profile(soup) -> dict:
    side = soup.select_one(".playerCardInfoSide")
    skill = soup.select_one(".etc.skill")
    traits = [text for node in soup.select(".skill_wrap .desc") if (text := _clean(node))]
    if not traits:
        traits = [alt.strip() for img in soup.select(".skill_wrap img") if (alt := img.get("alt"))]
    positions: list[dict[str, str]] = []
    for pos in soup.select(".info_ab .position"):
        label = _clean(pos.select_one(".txt")) or ""
        ovr = _clean(pos.select_one(".value")) or ""
        if not label and not ovr:
            continue
        positions.append({"pos": label, "ovr": ovr})
    return {
        "ovr": _clean(soup.select_one(".ovr")),
        "main_pos": _clean(side.select_one(".position")) if side else None,
        "salary": _clean(soup.select_one(".pay_side")) or _clean(soup.select_one(".pay")),
        "birth": _clean(soup.select_one(".etc.birth")),
        "height": _clean(soup.select_one(".etc.height")),
        "weight": _clean(soup.select_one(".etc.weight")),
        "body": _clean(soup.select_one(".etc.physical")),
        "skill_stars": skill.get_text().count("★") if skill else None,
        "weak_foot": _clean(soup.select_one(".etc.foot")),
        "fame": _clean(soup.select_one(".etc.season")),
        "nation": _clean(soup.select_one(".etc.nation .txt")),
        "club": _clean(soup.select_one(".etc.team .txt")),
        "traits": traits,
        "positions": positions,
    }


def _parse_summary(soup) -> tuple[list[dict[str, str]], str | None]:
    middle = soup.select_one(".content_middle")
    if middle is None:
        raise CrawlError("요약 능력치를 읽지 못했습니다.")
    items: list[dict[str, str]] = []
    total: str | None = None
    found = False
    for ul in middle.find_all("ul", recursive=False):
        for li in ul.find_all("li", class_="ab", recursive=False):
            found = True
            label = _metric_label(li)
            value = _metric_value(li)
            if label == _TOTAL_LABEL:
                total = value
                continue
            items.append({"label": label, "value": value})
    labels = [item["label"] for item in items]
    if not found or tuple(labels) not in (SUMMARY_LABELS, GK_SUMMARY_LABELS):
        raise CrawlError(f"요약 능력치 구성을 읽지 못했습니다: {labels}")
    return items, total


def _parse_abilities(soup) -> dict[str, list[dict]]:
    bottom = soup.select_one(".content_bottom")
    if bottom is None:
        raise CrawlError("세부 능력치를 읽지 못했습니다.")
    tab_root = bottom.select_one(".position_tabs")
    if tab_root is None:
        raise CrawlError("포지션 탭을 읽지 못했습니다.")
    tabs: list[tuple[str, int]] = []
    for link in tab_root.select("a"):
        label = link.get_text(strip=True)
        match = _TAB_ID.search(link.get("onclick") or "")
        if not label or match is None:
            raise CrawlError("포지션 탭을 읽지 못했습니다.")
        tabs.append((label, int(match.group(1))))
    if not tabs:
        raise CrawlError("포지션 탭을 읽지 못했습니다.")
    rows = bottom.select("ul.data_wrap_playerinfo > li.ab")
    if not rows:
        raise CrawlError("세부 능력치 항목을 읽지 못했습니다.")
    stats = [
        {
            "name": _metric_label(li),
            "value": _metric_value(li),
            "positions": _position_ids(li.get("data-positon")),
        }
        for li in rows
    ]
    abilities: dict[str, list[dict]] = {}
    for label, tab_id in tabs:
        if label in abilities:
            raise CrawlError(f"포지션 탭이 중복되었습니다: {label}")
        selected = stats if tab_id == _ALL_POSITIONS_TAB else [
            stat for stat in stats if tab_id in stat["positions"]
        ]
        abilities[label] = _group_stats(selected)
    return abilities


def _group_stats(stats: list[dict]) -> list[dict]:
    buckets: dict[str, list[dict[str, str]]] = {label: [] for label in _GROUP_ORDER}
    for stat in stats:
        group = _STAT_TO_GROUP.get(stat["name"])
        if group is None:
            raise CrawlError(f"능력치 그룹을 정하지 못했습니다: {stat['name']}")
        buckets[group].append({"name": stat["name"], "value": stat["value"]})
    return [
        {"label": label, "stats": items}
        for label, items in buckets.items()
        if items
    ]


def _metric_label(node) -> str:
    label = node.select_one(".txt")
    text = label.get_text(strip=True) if label else ""
    if not text:
        raise CrawlError("능력치 이름을 읽지 못했습니다.")
    return text


def _metric_value(node) -> str:
    value = node.select_one(".value")
    if value is None:
        raise CrawlError("능력치 값 칸을 읽지 못했습니다.")
    for diff in value.select(".diff"):
        diff.extract()
    text = value.get_text(strip=True)
    if not text:
        raise CrawlError("능력치 값이 비어 있습니다.")
    return text


def _position_ids(raw: str | None) -> set[int]:
    if not raw:
        return set()
    return {int(part) for part in raw.split(",") if part.strip().isdigit()}


def _clean(node) -> str | None:
    if node is None:
        return None
    text = _WHITESPACE.sub(" ", node.get_text(" ", strip=True)).strip()
    return text or None


def _parse_position_ovr(soup) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    codes = set(_POSITION_CODES)
    for node in soup.select(".position"):
        classes = node.get("class") or []
        code = next((name for name in classes if name in codes), None)
        if code is None:
            continue
        value = node.select_one(".value")
        if value is not None and value is not node:
            ovr = value.get_text(strip=True)
        elif "value" in classes:
            ovr = node.get_text(strip=True)
        else:
            ovr = ""
        if not ovr:
            continue
        items.append({"pos": code.upper(), "ovr": ovr})
    return items


def _parse_team_colors(soup) -> dict[str, list[dict]]:
    affiliation: list[dict] = []
    relation: list[dict] = []
    for node in soup.select(".selector_item"):
        classes = node.get("class") or []
        data_no = str(node.get("data-no") or "").strip()
        if not data_no or data_no == "0":
            continue
        kind = None
        for class_name in classes:
            if class_name.startswith("tdefault"):
                kind = "affiliation"
                break
            if class_name.startswith("tspecial"):
                kind = "relation"
                break
        if kind is None:
            continue
        name = node.get_text(strip=True)
        if name in _TEAM_COLOR_PLACEHOLDERS:
            continue
        item = {
            "id": int(data_no) if data_no.isdigit() else data_no,
            "name": name,
        }
        if kind == "affiliation":
            affiliation.append(item)
        else:
            relation.append(item)
    return {"affiliation": affiliation, "relation": relation}


def _parse_adaptations(soup) -> list[dict]:
    items: list[dict] = []
    for node in soup.select(".selector_item"):
        classes = node.get("class") or []
        if not any(_ADAP_CLASS.fullmatch(name) for name in classes):
            continue
        match = _GROW_ARG.search(node.get("onclick") or "")
        if match is None:
            continue
        text = node.get_text(strip=True)
        if not text:
            continue
        items.append({"text": text, "grow": int(match.group(1))})
    return items


def _parse_compare_spids(soup) -> list[int]:
    spids: list[int] = []
    seen: set[int] = set()
    for node in soup.find_all(True):
        match = _COMPARE_CALL.search(node.get("onclick") or "")
        if match is None:
            continue
        own = int(match.group(1))
        other = int(match.group(2))
        if other == own or other in seen:
            continue
        seen.add(other)
        spids.append(other)
    return spids


def _parse_compare(soup) -> list[dict]:
    calls = _compare_calls(soup)
    if not calls:
        return []
    images = _compare_season_images(calls)
    spids = [spid for _, spid in calls]
    if len(images) != len(spids):
        return [{"spid": spid} for spid in spids]
    rows: list[dict] = []
    for spid, image in zip(spids, images):
        season = _season_from_src(image.get("src") or "")
        if not season:
            return [{"spid": value} for value in spids]
        rows.append({"spid": spid, "season": season})
    return rows


def _compare_calls(soup) -> list[tuple[object, int]]:
    found = []
    for node in soup.find_all(True):
        match = _COMPARE_CALL.search(node.get("onclick") or "")
        if match is None:
            continue
        found.append((node, int(match.group(2))))
    return found


def _compare_season_images(calls) -> list:
    direct = [node.select_one(".season img") for node, _ in calls]
    if all(image is not None for image in direct):
        return direct
    beside = [_season_image_beside(node) for node, _ in calls]
    if all(image is not None for image in beside):
        return beside
    block = _lowest_common_ancestor([node for node, _ in calls])
    if block is None:
        return []
    return block.select(".season img")


def _season_image_beside(node):
    current = node.parent
    while current is not None and getattr(current, "name", None):
        calls = [
            child
            for child in current.find_all(True)
            if _COMPARE_CALL.search(child.get("onclick") or "")
        ]
        images = current.select(".season img")
        if len(calls) == 1 and len(images) == 1:
            return images[0]
        if len(calls) > 1:
            return None
        current = current.parent
    return None


def _lowest_common_ancestor(nodes):
    if not nodes:
        return None
    ancestors = []
    current = nodes[0]
    while current is not None:
        ancestors.append(current)
        current = getattr(current, "parent", None)
    common = set(ancestors)
    for node in nodes[1:]:
        chain = set()
        current = node
        while current is not None:
            chain.add(current)
            current = getattr(current, "parent", None)
        common &= chain
    for node in ancestors:
        if node in common:
            return node
    return None


def _current_price_text(html: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script"):
        script.decompose()
    lines = [line.strip() for line in soup.get_text("\n").splitlines() if line.strip()]
    seen_market = False
    for index, line in enumerate(lines):
        if "시세" in line:
            seen_market = True
        if not seen_market or "현재가" not in line:
            continue
        match = re.search(r"현재가\s*[:：]?\s*(.*)$", line)
        if match is None:
            continue
        rest = match.group(1).strip()
        if rest:
            return rest
        if index + 1 < len(lines):
            return lines[index + 1]
        return None
    return None


def _parse_career(soup) -> list[dict[str, str]]:
    rows = []
    for item in soup.select(".data_detail_club .data_table li"):
        rows.append(
            {
                "year": _cell_text(item, ".td.year"),
                "club": _cell_text(item, ".td.club"),
                "loan": _cell_text(item, ".td.rent"),
            }
        )
    return rows


def _cell_text(node, selector: str) -> str:
    found = node.select_one(selector)
    if found is None:
        return ""
    return found.get_text(strip=True)


def _parse_live(soup) -> dict[str, str | None] | None:
    root = soup.select_one(".data_detail_live")
    if root is None:
        return None
    scope = root.find_parent(id="liveContent") or root
    text = scope.get_text("\n", strip=True)
    parsed = {
        key: (match.group(1) if (match := pattern.search(text)) else None)
        for key, pattern in _LIVE_NUMBER.items()
    }
    if all(value is None for value in parsed.values()):
        return None
    return parsed


def _parse_ranker(soup) -> list[str] | None:
    root = soup.select_one(".ranker_record")
    if root is None:
        return None
    text = root.get_text(" ", strip=True)
    if not text or _RANKER_UNAVAILABLE in text or "불러올 수 없" in text:
        return None
    body = root.select_one("tbody") or root.select_one(".tbody")
    scope = body if body is not None else root
    cells = scope.select("td") or scope.select(".td")
    values = [cell.get_text(" ", strip=True) for cell in cells]
    values = [value for value in values if value]
    if not values:
        return None
    return values


@dataclass(frozen=True)
class SeasonMeta:
    season_id: int
    class_name: str
    season_img: str | None


@dataclass(frozen=True)
class SpidMeta:
    spid: int
    name: str
    season_id: int


def fetch_season_meta() -> list:
    return _fetch_json_list(SEASON_META_URL, "시즌 메타")


def fetch_spid_meta() -> list:
    return _fetch_json_list(SPID_META_URL, "선수 메타")


def parse_season_meta(rows: list) -> list[SeasonMeta]:
    if not isinstance(rows, list) or not rows:
        raise CrawlError("시즌 메타가 비어 있습니다.")
    found: dict[int, SeasonMeta] = {}
    for row in rows:
        if not isinstance(row, dict) or "seasonId" not in row or "className" not in row:
            raise CrawlError("시즌 메타 필드를 읽지 못했습니다.")
        season_id = row["seasonId"]
        class_name = row["className"]
        if isinstance(season_id, bool) or not isinstance(season_id, int):
            raise CrawlError("시즌 아이디를 읽지 못했습니다.")
        if not isinstance(class_name, str) or not class_name.strip():
            raise CrawlError("시즌 클래스명을 읽지 못했습니다.")
        image = row.get("seasonImg")
        if image is not None and not isinstance(image, str):
            raise CrawlError("시즌 이미지를 읽지 못했습니다.")
        found[season_id] = SeasonMeta(season_id, class_name.strip(), image or None)
    return list(found.values())


def parse_spid_meta(rows: list) -> list[SpidMeta]:
    if not isinstance(rows, list) or not rows:
        raise CrawlError("선수 메타가 비어 있습니다.")
    found: dict[int, SpidMeta] = {}
    for row in rows:
        if not isinstance(row, dict) or "id" not in row or "name" not in row:
            raise CrawlError("선수 메타 필드를 읽지 못했습니다.")
        spid = row["id"]
        name = row["name"]
        if isinstance(spid, bool) or not isinstance(spid, int) or spid < 100:
            raise CrawlError(f"선수 아이디를 읽지 못했습니다: {spid}")
        if not isinstance(name, str) or not name.strip():
            raise CrawlError(f"spid {spid} 선수명이 없습니다.")
        season_id = int(str(spid)[:3])
        found[spid] = SpidMeta(spid, name.strip(), season_id)
    return list(found.values())


def fetch_notice_list() -> str:
    return _fetch_text(NOTICE_LIST_URL, "공지 목록을 가져오지 못했습니다.")


def fetch_notice_article(source_url: str) -> str:
    return _fetch_text(
        source_url,
        "공지 본문을 가져오지 못했습니다.",
        headers={**_PAGE_HEADERS, "Referer": NOTICE_LIST_URL},
    )


def parse_notice_list(html: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    rows = soup.select(".list_wrap .tbody .tr")
    if not rows:
        raise CrawlError("공지 목록을 읽지 못했습니다.")
    notices: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        anchor = row.select_one("a[href]")
        if anchor is None:
            raise CrawlError("공지 링크를 읽지 못했습니다.")
        source_url = _notice_source_url(anchor.get("href") or "")
        title = _node_text(row.select_one(".td.subject"))
        if not title:
            raise CrawlError("공지 제목을 읽지 못했습니다.")
        if source_url in seen:
            continue
        seen.add(source_url)
        notices.append({"source_url": source_url, "title": title})
    if not notices:
        raise CrawlError("공지 목록을 읽지 못했습니다.")
    return notices


def parse_notice_article(html: str) -> dict[str, object]:
    soup = BeautifulSoup(html, "html.parser")
    header = soup.select_one(".view_header")
    body = soup.select_one(".content_body")
    if header is None or body is None:
        raise CrawlError("공지 본문을 읽지 못했습니다.")
    title = _node_text(header.select_one(".th.subject"))
    posted_text = _node_text(header.select_one(".th.date"))
    if not title:
        raise CrawlError("공지 제목을 읽지 못했습니다.")
    match = _SNAPSHOT_DATE.search(posted_text)
    if match is None:
        raise CrawlError("공지 날짜를 읽지 못했습니다.")
    images = image_urls(body)
    for tag in body.select("style, script"):
        tag.decompose()
    text = body.get_text("\n", strip=True)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    article = "\n".join(lines)
    if not article:
        raise CrawlError("공지 본문이 비어 있습니다.")
    posted_at = datetime(
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        tzinfo=_KST,
    )
    return {"title": title, "posted_at": posted_at, "body": article, "images": images}


def fetch_daily_page(kind: str) -> str:
    url = DAILY_PAGE_URLS.get(kind)
    if url is None:
        raise CrawlError(f"지원하지 않는 데일리 차트입니다: {kind}")
    return _fetch_text(url, f"{kind} 페이지를 가져오지 못했습니다.")


def fetch_match_record(str_date: str, n1_type: str, start_rank: str, end_rank: str) -> dict:
    headers = {
        **_DATACENTER_HEADERS,
        "Referer": DAILY_PAGE_URLS["dailyrecord"],
        "Accept": "application/json, text/javascript, */*; q=0.01",
    }
    try:
        response = httpx.get(
            MATCH_RECORD_URL,
            params={
                "strDate": str_date,
                "n1Type": n1_type,
                "n4StartRanking": start_rank,
                "n4EndRanking": end_rank,
            },
            headers=headers,
            timeout=30.0,
            follow_redirects=True,
        )
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPError as exc:
        raise CrawlError("경기 평균을 가져오지 못했습니다.") from exc
    except ValueError as exc:
        raise CrawlError("경기 평균 JSON을 읽지 못했습니다.") from exc
    if not isinstance(payload, dict):
        raise CrawlError("경기 평균 JSON을 읽지 못했습니다.")
    return payload


def parse_daily_html(kind: str, html: str) -> dict:
    if kind not in DAILY_PAGE_URLS:
        raise CrawlError(f"지원하지 않는 데일리 차트입니다: {kind}")
    soup = BeautifulSoup(html, "html.parser")
    snapshot_date = _snapshot_date(soup)
    if kind == "dailysquad":
        sections = [
            _position_section(soup),
            _formation_section(soup),
            _teamcolor_section(soup),
        ]
        match_query = None
    elif kind == "dailyrecord":
        sections = [_player_record_section(soup)]
        match_query = _match_query(soup)
    elif kind == "dailytrade":
        sections = [
            _trade_section(soup, "divBestTradeArea_price", "최고가 거래", False),
            _trade_section(soup, "divEnchanceArea_price", "최고가 강화 성공", True),
        ]
        match_query = None
    else:
        sections = _rank_sections(soup)
        match_query = None
    _require_sections(sections)
    return {
        "snapshot_date": snapshot_date,
        "sections": sections,
        "match_query": match_query,
    }


def parse_match_record(payload: dict) -> dict[str, object]:
    if not isinstance(payload, dict):
        raise CrawlError("경기 평균을 읽지 못했습니다.")
    dates = payload.get("date")
    if not isinstance(dates, list) or not dates:
        raise CrawlError("경기 평균 날짜를 읽지 못했습니다.")
    rows: list[dict[str, str]] = []
    for key, label in _MATCH_RECORD_FIELDS:
        series = payload.get(key)
        if not isinstance(series, list) or len(series) != len(dates):
            raise CrawlError(f"경기 평균 항목을 읽지 못했습니다: {label}")
        rows.append({"항목": label, "값": _format_stat(series[-1]), "images": []})
    return {"title": "경기 평균", "columns": ["항목", "값"], "rows": rows}


def _fetch_json_list(url: str, label: str) -> list:
    try:
        response = httpx.get(
            url,
            headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"},
            timeout=60.0,
            follow_redirects=True,
        )
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPError as exc:
        raise CrawlError(f"{label}를 가져오지 못했습니다.") from exc
    except ValueError as exc:
        raise CrawlError(f"{label} JSON을 읽지 못했습니다.") from exc
    if not isinstance(payload, list):
        raise CrawlError(f"{label} JSON을 읽지 못했습니다.")
    return payload


def _fetch_text(url: str, message: str, headers: dict | None = None) -> str:
    try:
        response = httpx.get(
            url,
            headers=_PAGE_HEADERS if headers is None else headers,
            timeout=30.0,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise CrawlError(message) from exc
    return response.text


def _notice_source_url(href: str) -> str:
    absolute = urljoin(NOTICE_LIST_URL, href.strip())
    parsed = urlparse(absolute)
    if parsed.netloc and parsed.netloc != urlparse(NEXON_ORIGIN).netloc:
        raise CrawlError("공지 링크를 읽지 못했습니다.")
    query = parse_qs(parsed.query)
    serial = ""
    for key, values in query.items():
        if key.lower() == "n4articlesn" and values:
            serial = values[0].strip()
            break
    if _NOTICE_SN.fullmatch(serial) is None:
        raise CrawlError("공지 링크를 읽지 못했습니다.")
    return f"{NEXON_ORIGIN}/news/notice/view?n4ArticleSN={serial}"


def _snapshot_date(soup) -> date:
    node = soup.select_one("#strDate")
    raw = (node.get("value") or "").strip() if node is not None else ""
    match = _SNAPSHOT_DATE.fullmatch(raw)
    if match is None:
        raise CrawlError("데일리 기준일을 읽지 못했습니다.")
    return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))


def _match_query(soup) -> dict[str, str]:
    return {
        "str_date": _input_value(soup, "#strDate"),
        "n1_type": _input_value(soup, "#hidType"),
        "start_rank": _input_value(soup, "#sRank"),
        "end_rank": _input_value(soup, "#eRank"),
    }


def _input_value(soup, selector: str) -> str:
    node = soup.select_one(selector)
    value = (node.get("value") or "").strip() if node is not None else ""
    if not value:
        raise CrawlError("경기 평균 조회 조건을 읽지 못했습니다.")
    return value


def _position_section(soup) -> dict[str, object]:
    root = soup.select_one(".formation_pl .each_ratio")
    if root is None:
        raise CrawlError("포지션 이용률을 읽지 못했습니다.")
    rows: list[dict[str, str]] = []
    for group in root.find_all(True, recursive=False):
        strong = group.select_one(".tit strong")
        if strong is None:
            continue
        group_name = strong.get_text(strip=True)
        rate = _node_text(strong.parent).replace(group_name, "", 1).strip()
        count = ""
        for child in group.find_all(True, recursive=False):
            if "desc" in (child.get("class") or []):
                count = _node_text(child)
                break
        boxes = group.select(".etc_box")
        if not boxes:
            raise CrawlError("포지션 이용률 항목이 없습니다.")
        for box in boxes:
            position = _node_text(box.select_one(".tit"))
            position_rate = _node_text(box.select_one(".desc"))
            if not position or not position_rate:
                raise CrawlError("포지션 이용률 칸을 읽지 못했습니다.")
            rows.append(
                _daily_row(
                    {
                        "그룹": group_name,
                        "그룹 비중": rate,
                        "인원": count,
                        "포지션": position,
                        "이용률": position_rate,
                    },
                    box,
                )
            )
    return _section(
        "포지션",
        ["그룹", "그룹 비중", "인원", "포지션", "이용률"],
        rows,
        "포지션 이용률을 읽지 못했습니다.",
    )


def _formation_section(soup) -> dict[str, object]:
    rows = []
    for item in soup.select(".formation_list__item"):
        name = _node_text(item.select_one(".txt"))
        usage = _node_text(item.select_one(".per"))
        if not name or not usage:
            raise CrawlError("포메이션 이용률을 읽지 못했습니다.")
        rows.append(_daily_row({"포메이션": name, "이용": usage}, item))
    return _section("포메이션", ["포메이션", "이용"], rows, "포메이션 이용률을 읽지 못했습니다.")


def _teamcolor_section(soup) -> dict[str, object]:
    rows = []
    for item in soup.select(".teamcolor_list__item"):
        name = _node_text(item.select_one(".txt"))
        usage = _node_text(item.select_one(".per"))
        if not name or not usage:
            raise CrawlError("팀컬러 이용률을 읽지 못했습니다.")
        rows.append(_daily_row({"팀컬러": name, "이용": usage}, item))
    return _section("팀컬러", ["팀컬러", "이용"], rows, "팀컬러 이용률을 읽지 못했습니다.")


def _player_record_section(soup) -> dict[str, object]:
    table = soup.select_one(".player_list_wrap")
    if table is None:
        raise CrawlError("개인 기록을 읽지 못했습니다.")
    headers: list[tuple[str, str]] = []
    for cell in table.select(".thead .th"):
        key = _class_token(cell, "p_")
        label = _node_text(cell)
        if key is None or not label:
            raise CrawlError("개인 기록 헤더를 읽지 못했습니다.")
        headers.append((key, label))
    if not headers:
        raise CrawlError("개인 기록 헤더를 읽지 못했습니다.")
    columns = [label for _, label in headers]
    rows: list[dict[str, str]] = []
    for row in table.select(".tbody .tr"):
        values: dict[str, str] = {}
        for cell in row.select(".td"):
            key = _class_token(cell, "p_")
            if key is None:
                continue
            if key == "p_name":
                values[key] = _node_text(cell.select_one(".name"))
            else:
                values[key] = _node_text(cell)
        if any(key not in values for key, _label in headers) or not values.get("p_name"):
            raise CrawlError("개인 기록 행을 읽지 못했습니다.")
        rows.append(_daily_row({label: values[key] for key, label in headers}, row))
    return _section("개인 기록", columns, rows, "개인 기록을 읽지 못했습니다.")


def _trade_section(soup, wrapper_id: str, title: str, include_owner: bool) -> dict[str, object]:
    message = f"{title} 표를 읽지 못했습니다."
    root = soup.select_one(f"#{wrapper_id}")
    if root is None:
        raise CrawlError(message)
    columns = ["선수", "spid", "강화", "가격"]
    if include_owner:
        columns.append("구단주")
    rows: list[dict[str, str]] = []
    for item in root.select(".item_list"):
        anchor = item.select_one("a.outlink")
        href = anchor.get("href") if anchor is not None else ""
        spid_match = _PLAYER_REF.search(href or "")
        strong_match = _PLAYER_STRONG.search(href or "")
        if spid_match is None or strong_match is None:
            raise CrawlError(message)
        name = _node_text(item.select_one(".nameWrap .name"))
        if not name:
            wrap = item.select_one(".player_wrap")
            name = (wrap.get("title") or "").strip() if wrap is not None else ""
        price = _node_text(item.select_one(".price"))
        if not name or not price:
            raise CrawlError(message)
        row = {
            "선수": name,
            "spid": spid_match.group(1),
            "강화": strong_match.group(1),
            "가격": price,
        }
        if include_owner:
            row["구단주"] = _node_text(item.select_one("p.txt .name"))
            if not row["구단주"]:
                raise CrawlError(message)
        rows.append(_daily_row(row, item))
    return _section(title, columns, rows, message)


def _rank_sections(soup) -> list[dict[str, object]]:
    boxes = soup.select(".rank_box")
    if not boxes:
        raise CrawlError("구단주 랭킹을 읽지 못했습니다.")
    sections = []
    for box in boxes:
        wrap = box.select_one(".rank_slider_wrap") or box
        title_node = wrap.select_one(".tit > .txt")
        title = _node_text(title_node)
        if not title:
            raise CrawlError("구단주 랭킹 제목을 읽지 못했습니다.")
        rows = []
        for item in wrap.select(".item_list"):
            name = _node_text(item.select_one(".name"))
            rank = _node_text(item.select_one(".rank span"))
            record = _node_text(item.select_one(".rank_win"))
            value = _node_text(item.select_one(".value"))
            if not name or not rank:
                raise CrawlError("구단주 랭킹 행을 읽지 못했습니다.")
            rows.append(
                _daily_row({"순위": rank, "구단주": name, "기록": record, "구단가치": value}, item)
            )
        sections.append(
            _section(title, ["순위", "구단주", "기록", "구단가치"], rows, "구단주 랭킹을 읽지 못했습니다.")
        )
    return sections


def is_remote_image_url(url: str) -> bool:
    if not url.startswith(("http://", "https://")):
        return False
    lowered = url.lower()
    return not any(marker in lowered for marker in _LOGO_MARKERS)


def image_urls(node) -> list[str]:
    if node is None:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for image in node.select("img"):
        src = (image.get("src") or "").strip()
        if not is_remote_image_url(src) or src in seen:
            continue
        seen.add(src)
        found.append(src)
    return found


def _cdn_image_urls(node) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for src in image_urls(node):
        lowered = src.lower()
        if "externalassets" not in lowered and "nexoncdn" not in lowered:
            continue
        if src in seen:
            continue
        seen.add(src)
        found.append(src)
    return found


def _daily_row(fields: dict[str, str], node) -> dict[str, object]:
    row: dict[str, object] = dict(fields)
    row["images"] = image_urls(node)
    return row


def _section(title: str, columns: list[str], rows: list[dict[str, object]], message: str) -> dict[str, object]:
    if not rows:
        raise CrawlError(message)
    return {"title": title, "columns": columns, "rows": rows}


def _require_sections(sections: list[dict[str, object]]) -> None:
    if not sections:
        raise CrawlError("데일리 표가 비어 있습니다.")
    for section in sections:
        rows = section.get("rows")
        if not isinstance(rows, list) or not rows:
            raise CrawlError("데일리 표가 비어 있습니다.")


def _class_token(node, prefix: str) -> str | None:
    for name in node.get("class") or []:
        if name.startswith(prefix):
            return name
    return None


def _format_stat(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CrawlError("경기 평균 값을 읽지 못했습니다.")
    if isinstance(value, int):
        return str(value)
    text = format(value, "f").rstrip("0").rstrip(".")
    return text or "0"


def _node_text(node) -> str:
    if node is None:
        return ""
    return _WHITESPACE.sub(" ", node.get_text(" ", strip=True)).strip()


@dataclass(frozen=True)
class TalkQuote:
    direction: str
    channel_name: str
    channel_code: str | None
    spoken_on: date | None
    subject: str | None
    quote: str
    video_id: str
    start_sec: int
    video_title: str | None
    video_url: str


@dataclass(frozen=True)
class TalkEvent:
    event_key: str
    kind: str
    event_on: date | None
    title: str
    detail: str | None
    expected: bool
    source_name: str | None
    source_url: str | None
    index_from: date | None
    index_to: date | None
    index_pct: Decimal | None
    quotes: tuple[TalkQuote, ...]


def fetch_talk_page() -> str:
    return _fetch_text(TALK_PAGE_URL, "피온랩 변수를 가져오지 못했습니다.")


def resolve_talk_date(text: str, today: date) -> date:
    match = _MONTH_DAY.search(text.strip())
    if match is None:
        raise CrawlError("날짜를 읽지 못했습니다.")
    month = int(match.group(1))
    day = int(match.group(2))
    try:
        found = date(today.year, month, day)
    except ValueError as exc:
        raise CrawlError("날짜를 읽지 못했습니다.") from exc
    if (found - today).days > _TALK_DATE_WINDOW:
        try:
            found = date(today.year - 1, month, day)
        except ValueError as exc:
            raise CrawlError("날짜를 읽지 못했습니다.") from exc
    return found


def parse_talk_page(html: str, today: date | None = None) -> list[TalkEvent]:
    current = today if today is not None else datetime.now(_KST).date()
    soup = BeautifulSoup(html, "html.parser")
    now_sections = soup.select("section.now")
    past_items = soup.select("section.past ol.evs > li.ev")
    season_sections = soup.select("section.season")
    if not past_items or not season_sections:
        raise CrawlError("변수 페이지를 읽지 못했습니다.")
    events = [_parse_upcoming(section, current) for section in now_sections]
    events.extend(_parse_past(item, current) for item in past_items)
    events.extend(_parse_season(section, current) for section in season_sections)
    return events


def _parse_upcoming(section, today: date) -> TalkEvent:
    event_key = str(section.get("id") or "").strip()
    if not event_key:
        raise CrawlError("변수 키를 읽지 못했습니다.")
    event_on = resolve_talk_date(_required_text(section, "header.now-h p.when b.num", "변수 날짜를 읽지 못했습니다."), today)
    title, expected = _upcoming_title(section)
    detail, source_name, source_url = _upcoming_detail(section)
    quotes: list[TalkQuote] = []
    for group in section.select("ul.stc"):
        direction = _list_direction(group)
        for item in group.find_all("li", recursive=False):
            if "sh" in (item.get("class") or []):
                continue
            quotes.append(_parse_talk_quote(item, today, direction))
    return TalkEvent(
        event_key=event_key,
        kind="upcoming",
        event_on=event_on,
        title=title,
        detail=detail,
        expected=expected,
        source_name=source_name,
        source_url=source_url,
        index_from=None,
        index_to=None,
        index_pct=None,
        quotes=tuple(quotes),
    )


def _parse_past(item, today: date) -> TalkEvent:
    event_key = str(item.get("id") or "").strip()
    if not event_key:
        raise CrawlError("변수 키를 읽지 못했습니다.")
    event_on = resolve_talk_date(_required_text(item, "button.ev-row span.d b.num", "변수 날짜를 읽지 못했습니다."), today)
    title = _required_text(item, "span.tt > b", "변수 제목을 읽지 못했습니다.")
    detail = _node_text(item.select_one("span.tt > small")) or None
    rate = item.select_one("span.r")
    # An event can already be listed while its post-event market index is pending.
    index_pct = None if rate is not None and rate.select_one(".wait") else _index_pct(_required_text(item, "span.r", "변화율을 읽지 못했습니다."))
    index_from, index_to, source_name, source_url = _past_source(item, today)
    quotes = tuple(
        _parse_talk_quote(quote, today) for quote in item.select("ul.ql > li")
    )
    return TalkEvent(
        event_key=event_key,
        kind="past",
        event_on=event_on,
        title=title,
        detail=detail,
        expected=False,
        source_name=source_name,
        source_url=source_url,
        index_from=index_from,
        index_to=index_to,
        index_pct=index_pct,
        quotes=quotes,
    )


def _parse_season(section, today: date) -> TalkEvent:
    heading = section.select_one("h2")
    image = heading.select_one("img") if heading is not None else None
    src = str(image.get("src") or "").strip() if image is not None else ""
    event_key = _season_from_src(src) if src else None
    if not event_key:
        raise CrawlError("시즌 이미지를 읽지 못했습니다.")
    for node in heading.select("img"):
        node.extract()
    title = _node_text(heading)
    if not title:
        raise CrawlError("시즌 제목을 읽지 못했습니다.")
    quotes = tuple(_parse_pin(pin, today) for pin in section.select("a.pin"))
    return TalkEvent(
        event_key=event_key,
        kind="season",
        event_on=None,
        title=title,
        detail=None,
        expected=False,
        source_name=None,
        source_url=None,
        index_from=None,
        index_to=None,
        index_pct=None,
        quotes=quotes,
    )


def _upcoming_title(section) -> tuple[str, bool]:
    heading = section.select_one("h2")
    if heading is None:
        raise CrawlError("변수 제목을 읽지 못했습니다.")
    expected = heading.select_one("span.est") is not None
    for node in heading.select("span.est"):
        node.extract()
    title = _node_text(heading)
    if not title:
        raise CrawlError("변수 제목을 읽지 못했습니다.")
    return title, expected


def _upcoming_detail(section) -> tuple[str | None, str | None, str | None]:
    node = section.select_one("p.what")
    detail = _node_text(node) or None
    if node is None:
        return None, None, None
    anchor = node.select_one("a[href]")
    if anchor is None:
        return detail, None, None
    source_name = _node_text(anchor)
    source_url = str(anchor.get("href") or "").strip()
    if not source_name or not source_url:
        raise CrawlError("출처를 읽지 못했습니다.")
    return detail, source_name, source_url


def _past_source(item, today: date) -> tuple[date, date, str, str | None]:
    node = item.select_one("div.ev-body p.src")
    text = _node_text(node)
    match = _INDEX_SPAN.search(text)
    if node is None or match is None:
        raise CrawlError("시장 지수 구간을 읽지 못했습니다.")
    index_from = resolve_talk_date(match.group(1), today)
    index_to = resolve_talk_date(match.group(2), today)
    anchor = node.select_one("a[href]")
    if anchor is not None:
        source_name = _node_text(anchor)
        source_url = str(anchor.get("href") or "").strip()
        if not source_name or not source_url:
            raise CrawlError("출처를 읽지 못했습니다.")
        return index_from, index_to, source_name, source_url
    parts = text.split("·", 1)
    source_name = parts[1].strip() if len(parts) == 2 else ""
    if not source_name:
        raise CrawlError("출처를 읽지 못했습니다.")
    return index_from, index_to, source_name, None


def _parse_talk_quote(item, today: date, direction: str | None = None) -> TalkQuote:
    found = direction if direction is not None else _arrow_direction(item)
    if found not in ("up", "down"):
        raise CrawlError("발언 방향을 읽지 못했습니다.")
    video_id, start_sec, channel_code, video_title, video_url = _media_fields(item.select_one("a.play"))
    quote = _node_text(item.select_one("p.q"))
    channel_name = _node_text(item.select_one("p.sn > b"))
    if not quote or not channel_name:
        raise CrawlError("발언을 읽지 못했습니다.")
    spoken_raw = _node_text(item.select_one("p.sn span.num"))
    spoken_on = resolve_talk_date(spoken_raw, today) if spoken_raw else None
    subject = _node_text(item.select_one("p.sn span.tg")) or None
    return TalkQuote(
        direction=found,
        channel_name=channel_name,
        channel_code=channel_code,
        spoken_on=spoken_on,
        subject=subject,
        quote=quote,
        video_id=video_id,
        start_sec=start_sec,
        video_title=video_title,
        video_url=video_url,
    )


def _parse_pin(pin, today: date) -> TalkQuote:
    classes = set(pin.get("class") or [])
    if "up" in classes:
        direction = "up"
    elif "down" in classes:
        direction = "down"
    else:
        raise CrawlError("발언 방향을 읽지 못했습니다.")
    video_id, start_sec, channel_code, video_title, video_url = _media_fields(pin)
    image = pin.select_one("img")
    channel_name = str(image.get("alt") or "").strip() if image is not None else ""
    match = _PIN_TITLE.search(str(pin.get("title") or "").strip())
    quote = match.group(2).strip() if match is not None else ""
    if match is None or not channel_name or not quote:
        raise CrawlError("발언을 읽지 못했습니다.")
    return TalkQuote(
        direction=direction,
        channel_name=channel_name,
        channel_code=channel_code,
        spoken_on=resolve_talk_date(match.group(1), today),
        subject=None,
        quote=quote,
        video_id=video_id,
        start_sec=start_sec,
        video_title=video_title,
        video_url=video_url,
    )


def _media_fields(anchor) -> tuple[str, int, str | None, str | None, str]:
    if anchor is None:
        raise CrawlError("발언 영상을 읽지 못했습니다.")
    video_id = str(anchor.get("data-play") or "").strip()
    video_url = str(anchor.get("href") or "").strip()
    if not video_id or not video_url:
        raise CrawlError("발언 영상을 읽지 못했습니다.")
    channel_code = str(anchor.get("data-ch") or "").strip() or None
    video_title = str(anchor.get("data-title") or "").strip() or None
    return video_id, _start_seconds(str(anchor.get("data-t") or "")), channel_code, video_title, video_url


def _start_seconds(raw: str) -> int:
    text = raw.strip()
    if not text.isdigit():
        raise CrawlError("발언 영상을 읽지 못했습니다.")
    return int(text)


def _list_direction(group) -> str:
    classes = set(group.get("class") or [])
    if "s-up" in classes and "s-down" not in classes:
        return "up"
    if "s-down" in classes and "s-up" not in classes:
        return "down"
    raise CrawlError("발언 방향을 읽지 못했습니다.")


def _arrow_direction(item) -> str:
    arrow = item.select_one("i.ar")
    classes = set(arrow.get("class") or []) if arrow is not None else set()
    if "up" in classes and "down" not in classes:
        return "up"
    if "down" in classes and "up" not in classes:
        return "down"
    raise CrawlError("발언 방향을 읽지 못했습니다.")


def _index_pct(text: str) -> Decimal:
    match = _INDEX_PCT.search(text.replace(",", ""))
    if match is None:
        raise CrawlError("변화율을 읽지 못했습니다.")
    return Decimal(match.group(1))


def _required_text(node, selector: str, message: str) -> str:
    text = _node_text(node.select_one(selector))
    if not text:
        raise CrawlError(message)
    return text

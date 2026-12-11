from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Sequence

from app.crawler import player_action_photo_url, player_face_photo_url


_POSITION_GRID = (
    "ST",
    "LW",
    "CF",
    "RW",
    "CAM",
    "LM",
    "CM",
    "RM",
    "CDM",
    "LWB",
    "CB",
    "RWB",
    "LB",
    "SW",
    "RB",
    "GK",
)
_RANKER_LABELS = (
    "출전",
    "득점",
    "도움",
    "유효슈팅",
    "일반슈팅",
    "패스성공률",
    "드리블성공률",
    "공중볼경합성공률",
    "가로채기",
    "태클성공률",
    "차단성공률",
    "선방",
    "평점",
)
_CHART_WIDTH = 720
_CHART_HEIGHT = 240
_CHART_PAD_LEFT = 96
_CHART_PAD_RIGHT = 16
_CHART_PAD_TOP = 20
_CHART_PAD_BOTTOM = 32
_MONTH_DAY = re.compile(r"^(\d+)\.(\d+)$")
_SEASON_FILE_CODE = re.compile(r"^[A-Za-z0-9_-]+$")
_NEXON_SEASON_PNG = (
    "https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/{code}.png"
)
_BORROWED_META_FIELDS = ("season_img", "salary", "base_ovr", "positions", "foot", "rating")


def format_bp(value: int | None) -> str:
    if value is None:
        return "-"
    return f"{value:,}"


def season_badge_url(meta: dict | None, season_code: str | None) -> str | None:
    if isinstance(meta, dict):
        img = meta.get("season_img")
        if isinstance(img, str) and img:
            return img
    if isinstance(season_code, str) and _SEASON_FILE_CODE.fullmatch(season_code):
        return _NEXON_SEASON_PNG.format(code=season_code)
    return None


def sort_price_points_by_month_day(points: Sequence[Any], anchor: date) -> list[Any]:
    ordered = sorted(
        enumerate(points),
        key=lambda item: _month_day_sort_key(item[0], item[1], anchor),
    )
    return [point for _, point in ordered]


def chart_price_points(points: Sequence[Any], anchor: date) -> list[dict[str, Any]]:
    return [
        {"label": _point_label(point), "value": int(_point_value(point))}
        for point in sort_price_points_by_month_day(points, anchor)
    ]


def price_point_anchor(
    points: Sequence[Any],
    last_run_at: datetime | None,
    registered_at: datetime,
) -> datetime:
    moments = [_point_crawled_at(point) for point in points]
    first = moments[0] if moments else None
    if isinstance(first, datetime) and all(moment == first for moment in moments):
        return first
    if last_run_at is not None:
        return last_run_at
    return registered_at


def player_view(row: dict[str, Any], *, active_strong: int) -> dict[str, Any]:
    meta = row.get("card_meta") or {}
    profile = _profile_dict(meta)
    bp_map = meta.get("bp_by_strong") or {}
    active_price = row.get("price")
    if active_price is None and bp_map:
        raw = bp_map.get(str(active_strong))
        if isinstance(raw, int):
            active_price = raw
    positions = (profile or {}).get("positions") or meta.get("positions") or []
    spid = row.get("spid")
    photo_url = row.get("photo_url")
    photo_fallback_url = None
    if _is_spid(spid):
        photo_url = photo_url or player_action_photo_url(spid)
        photo_fallback_url = player_face_photo_url(spid)
    return {
        **row,
        "photo_url": photo_url,
        "photo_fallback_url": photo_fallback_url,
        "meta": meta,
        "season_badge": season_badge_url(meta, row.get("season") or None),
        "positions": positions if isinstance(positions, list) else [],
        "foot": (profile or {}).get("weak_foot") or meta.get("foot"),
        "salary": (profile or {}).get("salary") or meta.get("salary"),
        "base_ovr": (profile or {}).get("ovr") or meta.get("base_ovr"),
        "rating": meta.get("rating"),
        "summary": _summary_chips(_ability_detail(meta)),
        "price_text": format_bp(active_price),
        "bp_by_strong": {
            int(k): v for k, v in bp_map.items() if str(k).isdigit() and v is not None
        },
    }


def player_detail_view(
    row: dict[str, Any],
    grades: list[dict[str, Any]],
    *,
    active_strong: int,
) -> dict[str, Any]:
    row = _merge_sibling_meta(row, grades, active_strong)
    view = player_view(row, active_strong=active_strong)
    detail = _ability_detail(view["meta"])
    profile = detail.get("profile") if detail else None
    if not isinstance(profile, dict):
        profile = None
    summary = detail.get("summary") if detail else []
    abilities = detail.get("abilities") if detail else {}
    view["detail"] = detail
    view["profile"] = profile
    view["display_ovr"] = (profile or {}).get("ovr") or view.get("base_ovr") or "-"
    view["display_salary"] = (profile or {}).get("salary") or view.get("salary") or "-"
    view["display_positions"] = (profile or {}).get("positions") or view["positions"]
    view["display_foot"] = (profile or {}).get("weak_foot") or view.get("foot")
    view["summary"] = summary if isinstance(summary, list) else []
    view["abilities"] = abilities if isinstance(abilities, dict) else {}
    filled = detail or {}
    view["position_ovr"] = _position_grid(filled.get("position_ovr"))
    view["team_colors"] = _team_colors(filled.get("team_colors"))
    view["career"] = _as_list(filled.get("career") or filled.get("club_career"))
    view["club_career"] = view["career"]
    view["live"] = _live(filled.get("live"))
    view["ranker"] = _ranker_line(filled.get("ranker"))
    price = filled.get("price") if isinstance(filled.get("price"), dict) else None
    view["price_points"] = _price_points(price)
    view["price_current"] = price.get("current_text") if isinstance(price, dict) else None
    if not isinstance(view["price_current"], str) or not view["price_current"]:
        view["price_current"] = None
    view["price_chart"] = price_chart(price)
    view["detail_missing"] = profile is None and price is None
    view["total"] = _detail_total(filled.get("total"))
    view["adaptations"] = _adaptations(filled.get("adaptations"))
    view["compare"] = _compare_rows(filled.get("compare"))
    view["compare_spids"] = _compare_spids(filled.get("compare_spids"))
    view["grades"] = [
        {
            "strong": grade["strong"],
            "bp_text": format_bp(grade.get("price")),
            "current": grade["strong"] == active_strong,
        }
        for grade in grades
    ]
    return view


def choose_collected_player(
    rows: list[dict[str, Any]],
    requested_strong: int,
) -> dict[str, Any] | None:
    indexed = _rows_by_strong(rows)
    if not indexed:
        return None
    requested = indexed.get(requested_strong)
    detail_row = _choose_detail_row(indexed, requested_strong)
    if requested is not None:
        return {
            "display": requested,
            "detail": detail_row,
            "requested_strong": requested_strong,
            "shown_strong": requested_strong,
            "note": None,
        }
    display = detail_row if detail_row is not None else indexed[min(indexed)]
    shown_strong = int(display["strong"])
    return {
        "display": display,
        "detail": detail_row,
        "requested_strong": requested_strong,
        "shown_strong": shown_strong,
        "note": f"{requested_strong}강 수집분이 없어 {shown_strong}강 수집분을 보여 줍니다.",
    }


def row_with_chosen_detail(choice: dict[str, Any]) -> dict[str, Any]:
    display = dict(choice["display"])
    detail_row = choice.get("detail")
    if not isinstance(detail_row, dict):
        return display
    if _stored_detail(display) is not None:
        return display
    borrowed = _stored_detail(detail_row)
    if borrowed is None:
        return display
    meta = dict(display.get("card_meta") or {})
    meta["detail"] = borrowed
    display["card_meta"] = meta
    return display


def list_collected_views(
    rows: list[dict[str, Any]],
    requested_strong: int,
    sort: str,
    order: str,
) -> list[dict[str, Any]]:
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        spid = row.get("spid")
        if isinstance(spid, bool) or not isinstance(spid, int):
            continue
        grouped.setdefault(spid, []).append(row)
    chosen: list[dict[str, Any]] = []
    for group in grouped.values():
        choice = choose_collected_player(group, requested_strong)
        if choice is None:
            continue
        row = _merge_sibling_meta(choice["display"], group, requested_strong)
        row["grade_note"] = choice["note"]
        chosen.append(row)
    return _sort_collected_rows(chosen, sort, order)


def list_card_search_views(
    cards: list[dict[str, Any]],
    grades: list[dict[str, Any]],
    requested_strong: int,
    sort: str,
    order: str,
) -> list[dict[str, Any]]:
    card_spids = {
        card.get("spid")
        for card in cards
        if _is_spid(card.get("spid"))
    }
    backed = [row for row in grades if _is_spid(row.get("spid")) and row["spid"] in card_spids]
    collected = list_collected_views(backed, requested_strong, sort, order)
    views = [player_view(row, active_strong=row["strong"]) for row in collected]
    seen = {view["spid"] for view in views}
    for card in cards:
        spid = card.get("spid")
        if not _is_spid(spid) or spid in seen:
            continue
        views.append(player_view(_card_only_row(card), active_strong=1))
    return _sort_collected_rows(views, sort, order)


def list_card_page_views(
    cards: list[dict[str, Any]],
    grades: list[dict[str, Any]],
    requested_strong: int,
) -> list[dict[str, Any]]:
    """넘겨준 카드 순서를 유지한 채 수집분과 카드만 있는 행을 한 줄로 합친다."""
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in grades:
        spid = row.get("spid")
        if _is_spid(spid):
            grouped.setdefault(spid, []).append(row)
    views: list[dict[str, Any]] = []
    for card in cards:
        spid = card.get("spid")
        if not _is_spid(spid):
            continue
        choice = choose_collected_player(grouped.get(spid, []), requested_strong)
        if choice is None:
            views.append(player_view(_card_only_row(card), active_strong=1))
            continue
        row = _merge_sibling_meta(choice["display"], grouped[spid], requested_strong)
        row["grade_note"] = choice["note"]
        shown = row.get("strong")
        views.append(
            player_view(row, active_strong=shown if _is_grade(shown) else requested_strong)
        )
    return views


def card_only_detail_view(card: dict[str, Any]) -> dict[str, Any]:
    return player_detail_view(_card_only_row(card), [], active_strong=1)


def _is_spid(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _card_only_row(card: dict[str, Any]) -> dict[str, Any]:
    season_img = card.get("season_img")
    meta: dict[str, Any] = {}
    if isinstance(season_img, str) and season_img:
        meta["season_img"] = season_img
    name = card.get("name")
    season = card.get("season")
    return {
        "spid": card.get("spid"),
        "name": name if isinstance(name, str) else "",
        "season": season if isinstance(season, str) else "",
        "strong": None,
        "price": None,
        "photo_url": None,
        "card_meta": meta,
        "crawled_at": "-",
        "grade_note": None,
    }


def price_chart(price: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(price, dict):
        return None
    points = [point for point in _as_list(price.get("points")) if isinstance(point, dict)]
    values: list[int] = []
    labels: list[str] = []
    for point in points:
        try:
            values.append(int(point["value"]))
        except (KeyError, TypeError, ValueError):
            continue
        labels.append(str(point.get("label") or ""))
    if len(values) < 2:
        return None
    low = min(values)
    high = max(values)
    span = high - low
    margin = max(span * 0.08, 1) if span else max(abs(low) * 0.05, 1)
    y_min = low - margin
    y_max = high + margin
    plot_width = _CHART_WIDTH - _CHART_PAD_LEFT - _CHART_PAD_RIGHT
    plot_height = _CHART_HEIGHT - _CHART_PAD_TOP - _CHART_PAD_BOTTOM
    last_index = len(values) - 1

    def x_at(index: int) -> float:
        if last_index == 0:
            return _CHART_PAD_LEFT + plot_width / 2
        return _CHART_PAD_LEFT + plot_width * index / last_index

    def y_at(value: int) -> float:
        return _CHART_PAD_TOP + plot_height * (y_max - value) / (y_max - y_min)

    polyline = " ".join(
        f"{x_at(index):.1f},{y_at(value):.1f}" for index, value in enumerate(values)
    )
    current = price.get("current_text")
    headline = current if isinstance(current, str) and current else format_bp(values[-1])
    if low == high:
        max_y = _CHART_PAD_TOP
        min_y = _CHART_HEIGHT - _CHART_PAD_BOTTOM
    else:
        max_y = y_at(high)
        min_y = y_at(low)
    return {
        "headline": headline,
        "polyline": polyline,
        "min_text": format_bp(low),
        "max_text": format_bp(high),
        "min_y": f"{min_y:.1f}",
        "max_y": f"{max_y:.1f}",
        "first_label": labels[0],
        "last_label": labels[-1],
        "first_x": f"{x_at(0):.1f}",
        "last_x": f"{x_at(last_index):.1f}",
        "view_box": f"0 0 {_CHART_WIDTH} {_CHART_HEIGHT}",
    }


def _point_label(point: Any) -> str:
    if isinstance(point, dict):
        label = point.get("label")
    else:
        label = getattr(point, "label", "")
    return str(label or "")


def _point_value(point: Any) -> Any:
    if isinstance(point, dict):
        return point["value"]
    return point.value


def _point_crawled_at(point: Any) -> datetime | None:
    if isinstance(point, dict):
        moment = point.get("crawled_at")
    else:
        moment = getattr(point, "crawled_at", None)
    if isinstance(moment, datetime):
        return moment
    return None


def _month_day_sort_key(index: int, point: Any, anchor: date) -> tuple:
    resolved = _resolve_month_day(_point_label(point), anchor)
    if resolved is None:
        return (1, index)
    return (0, resolved.toordinal(), index)


def _resolve_month_day(label: str, anchor: date) -> date | None:
    matched = _MONTH_DAY.fullmatch(label.strip())
    if matched is None:
        return None
    month = int(matched.group(1))
    day = int(matched.group(2))
    try:
        candidate = date(anchor.year, month, day)
    except ValueError:
        return None
    if candidate > anchor:
        try:
            return date(anchor.year - 1, month, day)
        except ValueError:
            return None
    return candidate


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _detail_total(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    return text


def _adaptations(value: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item in _as_list(value):
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        grow = item.get("grow")
        if not isinstance(text, str) or isinstance(grow, bool) or not isinstance(grow, int):
            continue
        text = text.strip()
        if not text:
            continue
        items.append({"text": text, "grow": grow})
    return items


def _compare_rows(value: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in _as_list(value):
        if not isinstance(item, dict):
            continue
        spid = item.get("spid")
        if isinstance(spid, bool) or not isinstance(spid, int):
            continue
        row: dict[str, Any] = {"spid": spid}
        season = item.get("season")
        if isinstance(season, str) and season.strip():
            row["season"] = season.strip()
        rows.append(row)
    return rows


def _compare_spids(value: Any) -> list[int]:
    spids: list[int] = []
    for item in _as_list(value):
        if isinstance(item, bool) or not isinstance(item, int):
            continue
        spids.append(item)
    return spids


def _team_colors(value: Any) -> dict[str, list]:
    colors = value if isinstance(value, dict) else {}
    return {
        "affiliation": _as_list(colors.get("affiliation")),
        "relation": _as_list(colors.get("relation")),
    }


def _live(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    if not any(value.get(key) for key in ("current", "high", "low")):
        return None
    return value


def _position_grid(value: Any) -> list[dict[str, str]]:
    found: dict[str, str] = {}
    for item in _as_list(value):
        if not isinstance(item, dict):
            continue
        pos = str(item.get("pos") or "").upper()
        ovr = str(item.get("ovr") or "").strip()
        if pos in _POSITION_GRID and ovr:
            found[pos] = ovr
    if not found:
        return []
    return [{"pos": pos, "ovr": found.get(pos, "-")} for pos in _POSITION_GRID]


def _price_points(price: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(price, dict):
        return []
    points = []
    for point in _as_list(price.get("points")):
        if not isinstance(point, dict):
            continue
        try:
            value = int(point["value"])
        except (KeyError, TypeError, ValueError):
            continue
        points.append({"label": str(point.get("label") or ""), "value": value})
    return points


def _ranker_line(value: Any) -> str | None:
    texts = _ranker_texts(value)
    if not texts:
        return None
    parts = []
    for index, text in enumerate(texts):
        label = _RANKER_LABELS[index] if index < len(_RANKER_LABELS) else ""
        parts.append(f"{label} {text}".strip())
    return " · ".join(parts)


def _ranker_texts(value: Any) -> list[str]:
    if isinstance(value, list):
        return [text for item in value if (text := str(item).strip())]
    if isinstance(value, dict):
        cells = value.get("cells")
        if isinstance(cells, list):
            texts = []
            for cell in cells:
                if isinstance(cell, dict):
                    text = str(cell.get("value") or "").strip()
                else:
                    text = str(cell).strip()
                if text:
                    texts.append(text)
            return texts
    return []


def _ability_detail(meta: dict[str, Any]) -> dict[str, Any] | None:
    raw = meta.get("detail")
    if not isinstance(raw, dict) or not raw:
        return None
    return raw


def _rows_by_strong(rows: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    indexed: dict[int, dict[str, Any]] = {}
    for row in rows:
        strong = row.get("strong")
        if isinstance(strong, bool) or not isinstance(strong, int):
            continue
        indexed[strong] = row
    return indexed


def _choose_detail_row(
    indexed: dict[int, dict[str, Any]],
    requested_strong: int,
) -> dict[str, Any] | None:
    requested = indexed.get(requested_strong)
    if requested is not None and _stored_detail(requested) is not None:
        return requested
    first = indexed.get(1)
    if first is not None and _stored_detail(first) is not None:
        return first
    for strong in sorted(indexed):
        if _stored_detail(indexed[strong]) is not None:
            return indexed[strong]
    return None


def _stored_detail(row: dict[str, Any]) -> dict[str, Any] | None:
    meta = row.get("card_meta")
    if not isinstance(meta, dict):
        return None
    return _ability_detail(meta)


def _merge_sibling_meta(
    display: dict[str, Any],
    siblings: list[dict[str, Any]],
    requested_strong: int,
) -> dict[str, Any]:
    merged = dict(display)
    indexed = _rows_by_strong(siblings)
    display_strong = display.get("strong")
    if _is_grade(display_strong):
        indexed[display_strong] = display
    sources = _meta_sources(
        indexed,
        display_strong if _is_grade(display_strong) else None,
        requested_strong,
    )
    meta = dict(merged.get("card_meta") or {})
    for field in _BORROWED_META_FIELDS:
        if not _meta_value_missing(field, meta.get(field)):
            continue
        for source in sources:
            source_meta = source.get("card_meta")
            if not isinstance(source_meta, dict):
                continue
            candidate = source_meta.get(field)
            if _meta_value_missing(field, candidate):
                continue
            if field == "positions" and isinstance(candidate, list):
                meta[field] = list(candidate)
            else:
                meta[field] = candidate
            break
    if _ability_detail(meta) is None:
        for source in sources:
            borrowed = _stored_detail(source)
            if borrowed is not None:
                meta["detail"] = borrowed
                break
    merged["card_meta"] = meta
    return merged


def _meta_sources(
    indexed: dict[int, dict[str, Any]],
    display_strong: int | None,
    requested_strong: int,
) -> list[dict[str, Any]]:
    ordered: list[dict[str, Any]] = []
    seen: set[int] = set()

    def add(strong: int | None) -> None:
        if not _is_grade(strong) or strong in seen or strong not in indexed:
            return
        seen.add(strong)
        ordered.append(indexed[strong])

    add(display_strong)
    add(requested_strong)
    add(1)
    for strong in sorted(indexed):
        add(strong)
    return ordered


def _is_grade(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _meta_value_missing(field: str, value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    if field == "positions" and isinstance(value, list) and not value:
        return True
    return False


def _profile_dict(meta: dict[str, Any]) -> dict[str, Any] | None:
    detail = _ability_detail(meta)
    if detail is None:
        return None
    profile = detail.get("profile")
    if not isinstance(profile, dict):
        return None
    return profile


def _summary_chips(detail: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(detail, dict):
        return []
    summary = detail.get("summary")
    if not isinstance(summary, list):
        return []
    chips: list[dict[str, Any]] = []
    for item in summary:
        if not isinstance(item, dict):
            continue
        label = item.get("label")
        if not isinstance(label, str) or not label.strip():
            continue
        value = item.get("value")
        if isinstance(value, str):
            value = value.strip()
            if not value:
                continue
        elif value is None:
            continue
        chips.append({"label": label.strip(), "value": value})
    return chips


def _sort_collected_rows(
    rows: list[dict[str, Any]],
    sort: str,
    order: str,
) -> list[dict[str, Any]]:
    descending = order == "desc"

    def key(row: dict[str, Any]):
        name = row.get("name") if isinstance(row.get("name"), str) else ""
        season = row.get("season") if isinstance(row.get("season"), str) else ""
        price = row.get("price")
        if isinstance(price, bool) or not isinstance(price, int):
            price = None
        if sort == "name":
            return (
                _text_sort_key(name, descending),
                _text_sort_key(season, False),
                _number_sort_key(price, True),
            )
        if sort == "season":
            return (
                _text_sort_key(season, descending),
                _text_sort_key(name, False),
                _number_sort_key(price, True),
            )
        return (
            _number_sort_key(price, descending),
            _text_sort_key(name, False),
            _text_sort_key(season, False),
        )

    return sorted(rows, key=key)


def _text_sort_key(value: str, descending: bool) -> tuple:
    text = value.strip()
    if text == "":
        return (1, "")
    if descending:
        return (0, tuple(-ord(char) for char in text.casefold()))
    return (0, text.casefold())


def _number_sort_key(value: int | None, descending: bool) -> tuple:
    if value is None:
        return (1, 0)
    if descending:
        return (0, -value)
    return (0, value)

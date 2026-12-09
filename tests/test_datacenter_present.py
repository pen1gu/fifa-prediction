from app.datacenter.present import (
    card_only_detail_view,
    choose_collected_player,
    list_card_page_views,
    list_card_search_views,
    list_collected_views,
    player_detail_view,
    player_view,
    row_with_chosen_detail,
    season_badge_url,
)


def _nexon_season(code: str) -> str:
    return (
        "https://ssl.nexon.com/s2/game/fc/online/obt/externalAssets/new/season/"
        f"{code}.png"
    )


def _grade(
    strong: int,
    meta: dict | None,
    *,
    price: int = 100,
    spid: int = 1,
    name: str = "손흥민",
    season: str = "23 TOTS",
) -> dict:
    return {
        "spid": spid,
        "name": name,
        "season": season,
        "strong": strong,
        "price": price,
        "photo_url": None,
        "card_meta": meta,
        "crawled_at": "2026-10-17 12:00",
    }


def _stored(strong: int, price: int, detail: dict | None, *, spid: int = 1, name: str = "사카") -> dict:
    meta: dict = {"salary": "24"}
    if detail is not None:
        meta["detail"] = detail
    return {
        "spid": spid,
        "name": name,
        "season": "HG",
        "strong": strong,
        "price": price,
        "photo_url": None,
        "card_meta": meta,
        "crawled_at": "2026-10-17 12:00",
    }


def test_choose_collected_player_picks_stored_requested_or_lowest_detail():
    # test_choose_collected_player_keeps_only_stored_grade_detail
    first = _stored(1, 100, {"profile": {"ovr": "107"}, "career": [{"club": "아스널"}]})
    choice = choose_collected_player([first], 5)
    assert choice is not None
    assert choice["shown_strong"] == 1
    assert choice["display"]["strong"] == 1
    assert choice["display"]["price"] == 100
    assert choice["note"] == "5강 수집분이 없어 1강 수집분을 보여 줍니다."
    merged = row_with_chosen_detail(choice)
    assert merged["strong"] == 1
    assert merged["price"] == 100
    assert merged["card_meta"]["detail"]["profile"]["ovr"] == "107"
    view = player_detail_view(merged, [first], active_strong=choice["shown_strong"])
    assert view["detail_missing"] is False
    assert view["profile"]["ovr"] == "107"
    assert view["career"][0]["club"] == "아스널"
    # test_choose_collected_player_borrows_detail_and_keeps_requested_price
    first = _stored(1, 100, {"profile": {"ovr": "107"}, "summary": [{"label": "속력", "value": "90"}]})
    fifth = _stored(5, 500, {})
    choice = choose_collected_player([first, fifth], 5)
    assert choice is not None
    assert choice["note"] is None
    assert choice["display"]["strong"] == 5
    assert choice["display"]["price"] == 500
    merged = row_with_chosen_detail(choice)
    assert merged["strong"] == 5
    assert merged["price"] == 500
    assert merged["card_meta"]["salary"] == "24"
    assert merged["card_meta"]["detail"]["profile"]["ovr"] == "107"
    assert fifth["card_meta"] == {"salary": "24", "detail": {}}
    view = player_detail_view(merged, [first, fifth], active_strong=5)
    assert view["strong"] == 5
    assert view["price_text"] == "500"
    assert view["profile"]["ovr"] == "107"
    assert view["summary"] == [{"label": "속력", "value": "90"}]
    assert view["detail_missing"] is False
    assert view["grades"][0]["current"] is False
    assert view["grades"][1]["current"] is True
    # test_choose_collected_player_uses_requested_detail
    first = _stored(1, 100, {"profile": {"ovr": "100"}})
    fifth = _stored(5, 500, {"profile": {"ovr": "110"}, "price": {"current_text": "5만"}})
    choice = choose_collected_player([fifth, first], 5)
    assert choice is not None
    assert choice["note"] is None
    merged = row_with_chosen_detail(choice)
    assert merged["strong"] == 5
    assert merged["price"] == 500
    assert merged["card_meta"]["detail"]["profile"]["ovr"] == "110"
    view = player_detail_view(merged, [first, fifth], active_strong=choice["shown_strong"])
    assert view["profile"]["ovr"] == "110"
    assert view["price_current"] == "5만"
    assert view["strong"] == 5
    # test_choose_collected_player_uses_lowest_detail_when_first_grade_is_empty
    third = _stored(3, 300, {"profile": {"ovr": "99"}})
    fifth = _stored(5, 500, None)
    choice = choose_collected_player([_stored(1, 100, None), fifth, third], 5)
    assert choice is not None
    merged = row_with_chosen_detail(choice)
    assert merged["strong"] == 5
    assert merged["price"] == 500
    assert merged["card_meta"]["detail"]["profile"]["ovr"] == "99"
    assert choice["note"] is None


def test_list_views_keep_collected_and_card_only_rows():
    # test_list_collected_views_keeps_players_missing_requested_grade
    rows = [
        _stored(1, 10, {"profile": {"ovr": "90"}}, spid=1, name="손흥민"),
        _stored(1, 20, {"profile": {"ovr": "88"}}, spid=2, name="김민재"),
        _stored(5, 50, None, spid=2, name="김민재"),
    ]
    listed = list_collected_views(rows, 5, "price", "desc")
    assert [item["spid"] for item in listed] == [2, 1]
    assert listed[0]["strong"] == 5
    assert listed[0]["price"] == 50
    assert listed[0]["grade_note"] is None
    assert listed[1]["strong"] == 1
    assert listed[1]["price"] == 10
    assert listed[1]["grade_note"] == "5강 수집분이 없어 1강 수집분을 보여 줍니다."
    # test_list_card_page_views_keeps_priceless_collected_before_earlier_name
    cards = [
        {"spid": 2, "name": "홍길동", "season": "TC"},
        {"spid": 1, "name": "김민재", "season": "HG"},
    ]
    grades = [_stored(1, 0, None, spid=2, name="홍길동")]
    grades[0]["price"] = None
    listed = list_card_page_views(cards, grades, 1)
    resorted = list_card_search_views(cards, grades, 1, "name", "asc")
    assert [item["spid"] for item in listed] == [2, 1]
    assert [item["spid"] for item in resorted] == [1, 2]
    assert listed[0]["price_text"] == "-"
    assert listed[1]["name"] == "김민재"
    assert listed[1]["price_text"] == "-"
    # test_list_card_search_views_shows_card_without_player_grade
    cards = [
        {"spid": 1, "name": "손흥민", "season": "HG", "season_img": "https://example.com/hg.png"},
        {"spid": 2, "name": "김민재", "season": "TC", "season_img": None},
    ]
    grades = [_stored(1, 100, None, spid=1, name="손흥민")]
    listed = list_card_search_views(cards, grades, 5, "price", "desc")
    assert [item["spid"] for item in listed] == [1, 2]
    assert listed[0]["price"] == 100
    assert listed[0]["grade_note"] == "5강 수집분이 없어 1강 수집분을 보여 줍니다."
    assert listed[1]["name"] == "김민재"
    assert listed[1]["season"] == "TC"
    assert listed[1]["price_text"] == "-"
    assert listed[1]["strong"] is None
    assert listed[1]["salary"] is None


def test_card_only_detail_view_keeps_name_and_season_when_detail_missing():
    view = card_only_detail_view(
        {"spid": 864200104, "name": "손흥민", "season": "23 TOTS"}
    )
    assert view["detail_missing"] is True
    assert view["name"] == "손흥민"
    assert view["season"] == "23 TOTS"
    assert view["spid"] == 864200104
    assert view["season_badge"] is None


def test_list_view_uses_sibling_profile_when_display_detail_is_missing():
    shown = _grade(5, {}, price=500)
    later = _grade(4, {"season_img": "https://example.com/later.png", "salary": "4"}, price=400)
    first = _grade(
        1,
        {
            "season_img": "https://example.com/first.png",
            "rating": "8.1",
            "detail": {
                "profile": {
                    "ovr": "107",
                    "salary": "30",
                    "positions": [{"pos": "LW", "ovr": "107"}],
                    "weak_foot": "5",
                },
                "summary": [
                    {"label": "스피드", "value": "99"},
                    {"label": "슛", "value": "  "},
                    {"label": "패스", "value": "88"},
                    {"label": "다이빙", "value": "90"},
                ],
            },
        },
        price=100,
    )
    listed = list_collected_views([shown, later, first], 5, "price", "desc")
    assert shown["card_meta"] == {}
    assert first["card_meta"]["detail"]["profile"]["ovr"] == "107"
    view = player_view(listed[0], active_strong=listed[0]["strong"])
    assert view["strong"] == 5
    assert view["price"] == 500
    assert view["salary"] == "30"
    assert view["base_ovr"] == "107"
    assert view["positions"] == [{"pos": "LW", "ovr": "107"}]
    assert view["foot"] == "5"
    assert view["rating"] == "8.1"
    assert view["season_badge"] == "https://example.com/first.png"
    assert view["summary"] == [
        {"label": "스피드", "value": "99"},
        {"label": "패스", "value": "88"},
        {"label": "다이빙", "value": "90"},
    ]


def test_list_view_fills_season_logo_from_sibling_when_requested_grade_is_missing():
    rows = [
        _grade(3, {}, price=30),
        _grade(4, {"season_img": "https://example.com/four.png"}, price=40),
    ]
    listed = list_collected_views(rows, 5, "price", "desc")
    view = player_view(listed[0], active_strong=listed[0]["strong"])
    assert listed[0]["strong"] == 3
    assert listed[0]["grade_note"] == "5강 수집분이 없어 3강 수집분을 보여 줍니다."
    assert view["season_badge"] == "https://example.com/four.png"


def test_season_badge_uses_sibling_image_or_filename_code():
    # test_detail_view_season_badge_uses_sibling_image
    shown = _grade(5, {}, season="23 TOTS")
    sibling = _grade(1, {"season_img": "https://example.com/first.png"})
    view = player_detail_view(shown, [shown, sibling], active_strong=5)
    assert shown["card_meta"] == {}
    assert view["season"] == "23 TOTS"
    assert view["season_badge"] == "https://example.com/first.png"
    # test_season_badge_url_uses_filename_code_when_meta_is_empty
    assert season_badge_url(None, "23TOTS") == _nexon_season("23TOTS")
    assert season_badge_url({}, "ICON_1") == _nexon_season("ICON_1")
    assert season_badge_url({}, "UCL-24") == _nexon_season("UCL-24")
    assert season_badge_url(None, "23 TOTS") is None
    assert season_badge_url({}, "23/TOTS") is None
    assert season_badge_url({"season_img": "https://cdn.example/s.png"}, "23TOTS") == "https://cdn.example/s.png"



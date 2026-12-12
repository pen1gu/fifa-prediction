import os
import threading
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Engine,
    Integer,
    JSON,
    Numeric,
    Text,
    UniqueConstraint,
    and_,
    bindparam,
    case,
    create_engine,
    func,
    insert,
    inspect,
    nulls_last,
    select,
    text,
    tuple_,
    update,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.price_signal import PriceAlertKey, judge_price_move, price_alert_key, should_open_price_alert

DEFAULT_DATABASE_URL = "sqlite:///data/app.sqlite3"

_engine_lock = threading.Lock()
_engine: Engine | None = None
_engine_source_url: str | None = None


class Base(DeclarativeBase):
    pass


class ResearchSnapshot(Base):
    __tablename__ = "research_snapshots"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Player(Base):
    __tablename__ = "players"

    spid: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    season: Mapped[str | None] = mapped_column(Text)
    strong: Mapped[int] = mapped_column(Integer, primary_key=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric)
    photo_url: Mapped[str | None] = mapped_column(Text)
    card_meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    crawled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Season(Base):
    __tablename__ = "seasons"

    season_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    class_name: Mapped[str] = mapped_column(Text, nullable=False)
    season_img: Mapped[str | None] = mapped_column(Text)


class Card(Base):
    __tablename__ = "cards"

    spid: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    season_id: Mapped[int] = mapped_column(Integer, nullable=False)


class Notice(Base):
    __tablename__ = "notices"

    source_url: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    images: Mapped[list | None] = mapped_column(JSON, nullable=True)
    interpretation: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    crawled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NoticeSchedule(Base):
    __tablename__ = "notice_schedule"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TalkEvent(Base):
    __tablename__ = "talk_events"

    event_key: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    event_on: Mapped[date | None] = mapped_column(Date)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[str | None] = mapped_column(Text)
    expected: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source_name: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    index_from: Mapped[date | None] = mapped_column(Date)
    index_to: Mapped[date | None] = mapped_column(Date)
    index_pct: Mapped[Decimal | None] = mapped_column(Numeric)
    crawled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TalkQuote(Base):
    __tablename__ = "talk_quotes"

    event_key: Mapped[str] = mapped_column(Text, primary_key=True)
    video_id: Mapped[str] = mapped_column(Text, primary_key=True)
    start_sec: Mapped[int] = mapped_column(Integer, primary_key=True)
    direction: Mapped[str] = mapped_column(Text, primary_key=True)
    channel_name: Mapped[str] = mapped_column(Text, nullable=False)
    channel_code: Mapped[str | None] = mapped_column(Text)
    spoken_on: Mapped[date | None] = mapped_column(Date)
    subject: Mapped[str | None] = mapped_column(Text)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    video_title: Mapped[str | None] = mapped_column(Text)
    video_url: Mapped[str] = mapped_column(Text, nullable=False)
    crawled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TalkSchedule(Base):
    __tablename__ = "talk_schedule"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DailySnapshot(Base):
    __tablename__ = "daily_snapshots"

    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    snapshot_date: Mapped[date] = mapped_column(Date, primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    crawled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PriceWatch(Base):
    __tablename__ = "price_watches"

    spid: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    strong: Mapped[int] = mapped_column(Integer, primary_key=True)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_current_text: Mapped[str | None] = mapped_column(Text)
    image_urls: Mapped[list | None] = mapped_column(JSON, nullable=True)


class PricePoint(Base):
    __tablename__ = "price_points"

    spid: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    strong: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    crawled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PriceJudgment(Base):
    __tablename__ = "price_judgments"

    spid: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    strong: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(Text, primary_key=True)
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    previous_label: Mapped[str | None] = mapped_column(Text)
    current_value: Mapped[int | None] = mapped_column(BigInteger)
    previous_value: Mapped[int | None] = mapped_column(BigInteger)
    pct: Mapped[Decimal | None] = mapped_column(Numeric)
    judged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PriceAlert(Base):
    __tablename__ = "price_alerts"
    __table_args__ = (
        UniqueConstraint(
            "spid",
            "strong",
            "direction",
            "label",
            name="uq_price_alerts_spid_strong_direction_label",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    spid: Mapped[int] = mapped_column(BigInteger, nullable=False)
    strong: Mapped[int] = mapped_column(Integer, nullable=False)
    direction: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    current_value: Mapped[int | None] = mapped_column(BigInteger)
    previous_value: Mapped[int | None] = mapped_column(BigInteger)
    pct: Mapped[Decimal | None] = mapped_column(Numeric)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Forecast(Base):
    __tablename__ = "forecasts"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    spid: Mapped[int] = mapped_column(BigInteger, nullable=False)
    strong: Mapped[int] = mapped_column(Integer, nullable=False)
    signal: Mapped[str] = mapped_column(Text, nullable=False)
    score: Mapped[Decimal | None] = mapped_column(Numeric)
    factors: Mapped[list] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 종합 의견·위험·시세 요약 같은 풀어쓴 근거. 예전 행은 비어 있다.
    detail: Mapped[dict | None] = mapped_column(JSON)


class AppUser(Base):
    __tablename__ = "app_users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    subscribed: Mapped[bool] = mapped_column(Boolean, nullable=False)


class SquadAgentPlan(Base):
    __tablename__ = "squad_agent_plans"

    token: Mapped[str] = mapped_column(Text, primary_key=True)
    feed_id: Mapped[str] = mapped_column(Text, nullable=False)
    budget_bp: Mapped[int | None] = mapped_column(BigInteger)
    deadline: Mapped[date | None] = mapped_column(Date)
    report: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AlertInbox(Base):
    __tablename__ = "alert_inbox"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    alert_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)


def save_squad_agent_plan(token: str, feed_id: str, budget_bp: int | None, deadline: date | None, report: dict, checked_at: datetime, next_check_at: datetime | None) -> None:
    engine = _current_engine()
    _ensure_schema(engine)
    with Session(engine) as session:
        session.add(SquadAgentPlan(token=token, feed_id=feed_id, budget_bp=budget_bp, deadline=deadline, report=report, created_at=checked_at, checked_at=checked_at, next_check_at=next_check_at))
        session.commit()


def get_squad_agent_plan(token: str) -> SquadAgentPlan | None:
    engine = _current_engine()
    _ensure_schema(engine)
    with Session(engine) as session:
        return session.get(SquadAgentPlan, token)


def list_due_squad_agent_plans(now: datetime) -> list[str]:
    engine = _current_engine()
    _ensure_schema(engine)
    with Session(engine) as session:
        return list(session.scalars(select(SquadAgentPlan.token).where(SquadAgentPlan.next_check_at <= now)))


def update_squad_agent_plan(token: str, report: dict, checked_at: datetime, next_check_at: datetime | None) -> None:
    engine = _current_engine()
    _ensure_schema(engine)
    with Session(engine) as session:
        plan = session.get(SquadAgentPlan, token)
        if plan is None:
            raise LookupError("구매 계획을 찾지 못했습니다.")
        plan.report = report
        plan.checked_at = checked_at
        plan.next_check_at = next_check_at
        session.commit()


@dataclass(frozen=True)
class PlayerRow:
    spid: int
    name: str
    season: str | None
    strong: int
    price: int | None
    photo_url: str | None
    card_meta: dict | None
    crawled_at: datetime


def database_url() -> str:
    load_env_file()
    url = os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
    _bind_engine(url)
    return url


def database_target(url: str | None = None) -> str:
    parsed = urlparse(url or database_url())
    host = parsed.hostname or "localhost"
    name = parsed.path.lstrip("/") or "(unknown)"
    return f"{host}/{name}"


def upsert_players(cards: list[PlayerRow]) -> tuple[int, int]:
    engine = _current_engine()
    _ensure_schema(engine)
    if not cards:
        return 0, 0
    with Session(engine) as session:
        existing = _existing_keys(session, cards)
        session.execute(_upsert_statement(), [_card_params(card) for card in cards])
        session.commit()
    inserted = sum(1 for card in cards if (card.spid, card.strong) not in existing)
    updated = len(cards) - inserted
    return inserted, updated


_SORT_COLUMNS = {
    "name": Player.name,
    "season": Player.season,
    "price": Player.price,
}


def list_players(
    name: str,
    strong: int,
    sort: str = "price",
    order: str = "desc",
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[PlayerRow], int]:
    engine = _current_engine()
    _ensure_schema(engine)
    listed = select(
        Player.spid,
        Player.name,
        Player.season,
        Player.strong,
        Player.price,
        Player.photo_url,
        Player.crawled_at,
    ).where(Player.strong == strong)
    if name != "":
        listed = listed.where(Player.name.like(f"%{name}%"))
    
    count_query = select(func.count()).select_from(Player).where(Player.strong == strong)
    if name != "":
        count_query = count_query.where(Player.name.like(f"%{name}%"))
    
    listed = listed.order_by(*_order_by(sort, order)).limit(limit).offset(offset)
    with Session(engine) as session:
        total = session.scalar(select(func.count()).select_from(Player))
        filtered_count = session.scalar(count_query)
        rows = session.execute(listed).all()
        players = [_tuple_to_player_row(row) for row in rows]
    return players, int(total or 0), int(filtered_count or 0)


def list_datacenter_cards(
    name: str,
    limit: int = 100,
    offset: int = 0,
    strong: int = 1,
    sort: str = "price",
    order: str = "desc",
) -> tuple[list["CardRow"], int, int]:
    """카드 명단을 수집 여부 다음 sort로 SQL에서 페이지한다.

    total은 카드 전체 수, filtered는 이름 조건에 맞는 카드 수다.
    """
    engine = _current_engine()
    _ensure_schema(engine)
    name_filter = Card.name.like(f"%{name}%") if name != "" else None
    listed = _datacenter_card_page(strong, sort, order)
    if name_filter is not None:
        listed = listed.where(name_filter)
    listed = listed.limit(limit).offset(offset)
    with Session(engine) as session:
        total = int(session.scalar(select(func.count()).select_from(Card)) or 0)
        if name_filter is None:
            filtered_count = total
        else:
            filtered_count = int(
                session.scalar(select(func.count()).select_from(Card).where(name_filter)) or 0
            )
        found = session.execute(listed).all()
    cards = [
        CardRow(
            spid=int(card.spid),
            name=card.name,
            season_id=int(card.season_id),
            class_name=class_name,
            season_img=season_img,
        )
        for card, class_name, season_img in found
    ]
    return cards, total, filtered_count


def get_player(spid: int, strong: int) -> PlayerRow | None:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = select(Player).where(Player.spid == spid, Player.strong == strong)
    with Session(engine) as session:
        row = session.scalar(stmt)
        if row is None:
            return None
        return _player_to_row(row)


def list_all_players() -> list[PlayerRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = select(Player).order_by(Player.strong.asc(), Player.name.asc())
    with Session(engine) as session:
        rows = session.scalars(stmt).all()
        return [_player_to_row(row) for row in rows]


@dataclass(frozen=True)
class SeasonRow:
    season_id: int
    class_name: str
    season_img: str | None


@dataclass(frozen=True)
class CardRow:
    spid: int
    name: str
    season_id: int
    class_name: str | None = None
    season_img: str | None = None


@dataclass(frozen=True)
class NoticeRow:
    source_url: str
    title: str
    posted_at: datetime | None
    body: str
    images: tuple[str, ...]
    crawled_at: datetime
    interpretation: dict | None = None


@dataclass(frozen=True)
class NoticeScheduleRow:
    next_run_at: datetime | None
    last_run_at: datetime | None


@dataclass(frozen=True)
class TalkEventRow:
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
    crawled_at: datetime


@dataclass(frozen=True)
class TalkQuoteRow:
    event_key: str
    video_id: str
    start_sec: int
    direction: str
    channel_name: str
    channel_code: str | None
    spoken_on: date | None
    subject: str | None
    quote: str
    video_title: str | None
    video_url: str
    crawled_at: datetime


@dataclass(frozen=True)
class TalkScheduleRow:
    next_run_at: datetime | None
    last_run_at: datetime | None


@dataclass(frozen=True)
class DailySnapshotRow:
    kind: str
    snapshot_date: date
    payload: dict
    crawled_at: datetime


@dataclass(frozen=True)
class PricePointRow:
    label: str
    value: int
    crawled_at: datetime


@dataclass(frozen=True)
class PriceWatchRow:
    spid: int
    strong: int
    name: str
    registered_at: datetime
    next_run_at: datetime
    last_run_at: datetime | None
    last_current_text: str | None
    image_urls: tuple[str, ...]
    points: tuple[PricePointRow, ...]
    photo_url: str | None = None
    season: str | None = None
    card_meta: dict | None = None


@dataclass(frozen=True)
class DuePriceWatch:
    spid: int
    strong: int


@dataclass(frozen=True)
class AlertInboxRow:
    spid: int
    strong: int
    name: str
    direction: str
    label: str
    current_value: int | None
    previous_value: int | None
    pct: Decimal | None
    created_at: datetime


@dataclass(frozen=True)
class PriceJudgmentRow:
    spid: int
    strong: int
    name: str
    label: str
    verdict: str
    previous_label: str | None
    current_value: int | None
    previous_value: int | None
    pct: Decimal | None
    judged_at: datetime


@dataclass(frozen=True)
class ForecastRow:
    signal: str
    score: Decimal | None
    factors: list
    created_at: datetime
    detail: dict | None = None


NOTICE_SCHEDULE_ID = 1
TALK_SCHEDULE_ID = 1
_INSERT_CHUNK = 3000


def list_seasons() -> list[SeasonRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = select(Season).order_by(Season.season_id.asc())
    with Session(engine) as session:
        rows = session.scalars(stmt).all()
    return [
        SeasonRow(
            season_id=int(row.season_id),
            class_name=row.class_name,
            season_img=row.season_img,
        )
        for row in rows
    ]


def upsert_seasons(rows: list[SeasonRow]) -> int:
    engine = _current_engine()
    _ensure_schema(engine)
    if not rows:
        return 0
    statement = _season_upsert()
    params = [
        {
            "season_id": row.season_id,
            "class_name": row.class_name,
            "season_img": row.season_img,
        }
        for row in rows
    ]
    _execute_chunks(engine, statement, params)
    return len(rows)


def upsert_cards(rows: list[CardRow]) -> int:
    engine = _current_engine()
    _ensure_schema(engine)
    if not rows:
        return 0
    statement = _card_upsert()
    params = [
        {"spid": row.spid, "name": row.name, "season_id": row.season_id}
        for row in rows
    ]
    _execute_chunks(engine, statement, params)
    return len(rows)


def search_cards(name: str) -> tuple[list[CardRow], int]:
    engine = _current_engine()
    _ensure_schema(engine)
    with Session(engine) as session:
        total = session.scalar(select(func.count()).select_from(Card))
        if name == "":
            return [], int(total or 0)
        stmt = (
            select(Card, Season.class_name, Season.season_img)
            .outerjoin(Season, Season.season_id == Card.season_id)
            .where(Card.name.like(f"%{name}%"))
            .order_by(Card.name.asc(), Card.spid.asc())
        )
        found = session.execute(stmt).all()
    cards = [
        CardRow(
            spid=int(card.spid),
            name=card.name,
            season_id=int(card.season_id),
            class_name=class_name,
            season_img=season_img,
        )
        for card, class_name, season_img in found
    ]
    return cards, int(total or 0)


def get_card(spid: int) -> CardRow | None:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(Card, Season.class_name, Season.season_img)
        .outerjoin(Season, Season.season_id == Card.season_id)
        .where(Card.spid == spid)
    )
    with Session(engine) as session:
        found = session.execute(stmt).first()
    if found is None:
        return None
    card, class_name, season_img = found
    return CardRow(
        spid=int(card.spid),
        name=card.name,
        season_id=int(card.season_id),
        class_name=class_name,
        season_img=season_img,
    )


def _datacenter_card_page(strong: int, sort: str, order: str):
    """수집된 spid를 앞에 두고, 요청 강화 시세가 없으면 그 그룹 뒤로 보낸다."""
    collected_ids = select(Player.spid).distinct().subquery()
    grade_price = (
        select(Player.spid.label("spid"), Player.price.label("price"))
        .where(Player.strong == strong)
        .subquery()
    )
    collected_first = case((collected_ids.c.spid.is_not(None), 0), else_=1)
    descending = order == "desc"
    order_by = [collected_first]
    if sort == "name":
        order_by.append(Card.name.desc() if descending else Card.name.asc())
    elif sort == "season":
        order_by.append(case((Season.class_name.is_(None), 1), else_=0))
        order_by.append(Season.class_name.desc() if descending else Season.class_name.asc())
    else:
        order_by.append(case((grade_price.c.price.is_(None), 1), else_=0))
        order_by.append(grade_price.c.price.desc() if descending else grade_price.c.price.asc())
    order_by.append(Card.spid.asc())
    return (
        select(Card, Season.class_name, Season.season_img)
        .outerjoin(Season, Season.season_id == Card.season_id)
        .outerjoin(collected_ids, collected_ids.c.spid == Card.spid)
        .outerjoin(grade_price, grade_price.c.spid == Card.spid)
        .order_by(*order_by)
    )


def detail_needs_collect(card_meta: dict | None) -> bool:
    """detail이 없거나, 프로필과 시세가 둘 다 없으면 다시 수집한다."""
    if not isinstance(card_meta, dict):
        return True
    detail = card_meta.get("detail")
    if not isinstance(detail, dict) or not detail:
        return True
    if isinstance(detail.get("profile"), dict):
        return False
    return not _detail_has_price_points(detail)


def _detail_has_price_points(detail: dict) -> bool:
    price = detail.get("price")
    if not isinstance(price, dict):
        return False
    points = price.get("points")
    if isinstance(points, (list, tuple, dict, str)):
        return len(points) > 0
    return False


def list_cards_missing_detail(strong: int) -> list[CardRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(Card, Season.class_name, Season.season_img, Player.card_meta)
        .outerjoin(Season, Season.season_id == Card.season_id)
        .outerjoin(Player, and_(Player.spid == Card.spid, Player.strong == strong))
        .order_by(Card.spid.asc())
    )
    with Session(engine) as session:
        found = session.execute(stmt).all()
    missing: list[CardRow] = []
    for card, class_name, season_img, card_meta in found:
        if not detail_needs_collect(card_meta):
            continue
        missing.append(
            CardRow(
                spid=int(card.spid),
                name=card.name,
                season_id=int(card.season_id),
                class_name=class_name,
                season_img=season_img,
            )
        )
    return missing


def upsert_notices(rows: list[NoticeRow]) -> int:
    engine = _current_engine()
    _ensure_schema(engine)
    if not rows:
        return 0
    statement = _notice_upsert()
    params = [
        {
            "source_url": row.source_url,
            "title": row.title,
            "posted_at": row.posted_at,
            "body": row.body,
            "images": list(row.images),
            "interpretation": row.interpretation,
            "crawled_at": row.crawled_at,
        }
        for row in rows
    ]
    _execute_chunks(engine, statement, params)
    return len(rows)


def list_notices() -> list[NoticeRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = select(Notice).order_by(nulls_last(Notice.posted_at.desc()), Notice.title.asc())
    with Session(engine) as session:
        rows = session.scalars(stmt).all()
    return [
        NoticeRow(
            source_url=row.source_url,
            title=row.title,
            posted_at=row.posted_at,
            body=row.body,
            images=_stored_urls(row.images),
            crawled_at=row.crawled_at,
            interpretation=_stored_interpretation(row.interpretation),
        )
        for row in rows
    ]


def save_notice_interpretation(source_url: str, interpretation: dict) -> None:
    engine = _current_engine()
    _ensure_schema(engine)
    statement = (
        update(Notice)
        .where(Notice.source_url == source_url)
        .values(interpretation=interpretation)
    )
    with Session(engine) as session:
        result = session.execute(statement)
        if result.rowcount != 1:
            session.rollback()
            raise RuntimeError("공지 해석을 갱신하지 못했습니다.")
        session.commit()


def get_notice_schedule() -> NoticeScheduleRow | None:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = select(NoticeSchedule).where(NoticeSchedule.id == NOTICE_SCHEDULE_ID)
    with Session(engine) as session:
        row = session.scalar(stmt)
    if row is None:
        return None
    return NoticeScheduleRow(next_run_at=row.next_run_at, last_run_at=row.last_run_at)


def save_notice_schedule(next_run_at: datetime, last_run_at: datetime) -> None:
    engine = _current_engine()
    _ensure_schema(engine)
    statement = _notice_schedule_upsert()
    params = {
        "id": NOTICE_SCHEDULE_ID,
        "next_run_at": next_run_at,
        "last_run_at": last_run_at,
    }
    with Session(engine) as session:
        session.execute(statement, params)
        session.commit()


def upsert_talk_events(rows: list[TalkEventRow]) -> int:
    engine = _current_engine()
    _ensure_schema(engine)
    if not rows:
        return 0
    statement = _talk_event_upsert()
    params = [
        {
            "event_key": row.event_key,
            "kind": row.kind,
            "event_on": row.event_on,
            "title": row.title,
            "detail": row.detail,
            "expected": row.expected,
            "source_name": row.source_name,
            "source_url": row.source_url,
            "index_from": row.index_from,
            "index_to": row.index_to,
            "index_pct": row.index_pct,
            "crawled_at": row.crawled_at,
        }
        for row in rows
    ]
    _execute_chunks(engine, statement, params)
    return len(rows)


def upsert_talk_quotes(rows: list[TalkQuoteRow]) -> int:
    engine = _current_engine()
    _ensure_schema(engine)
    if not rows:
        return 0
    statement = _talk_quote_upsert()
    params = [
        {
            "event_key": row.event_key,
            "video_id": row.video_id,
            "start_sec": row.start_sec,
            "direction": row.direction,
            "channel_name": row.channel_name,
            "channel_code": row.channel_code,
            "spoken_on": row.spoken_on,
            "subject": row.subject,
            "quote": row.quote,
            "video_title": row.video_title,
            "video_url": row.video_url,
            "crawled_at": row.crawled_at,
        }
        for row in rows
    ]
    _execute_chunks(engine, statement, params)
    return len(rows)


def list_talk_events() -> list[TalkEventRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = select(TalkEvent).order_by(
        nulls_last(TalkEvent.event_on.desc()),
        TalkEvent.event_key.asc(),
    )
    with Session(engine) as session:
        found = session.scalars(stmt).all()
    return [
        TalkEventRow(
            event_key=row.event_key,
            kind=row.kind,
            event_on=row.event_on,
            title=row.title,
            detail=row.detail,
            expected=bool(row.expected),
            source_name=row.source_name,
            source_url=row.source_url,
            index_from=row.index_from,
            index_to=row.index_to,
            index_pct=row.index_pct,
            crawled_at=row.crawled_at,
        )
        for row in found
    ]


def list_talk_quotes() -> list[TalkQuoteRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    direction_rank = case((TalkQuote.direction == "up", 0), else_=1)
    stmt = select(TalkQuote).order_by(
        TalkQuote.event_key.asc(),
        direction_rank,
        nulls_last(TalkQuote.spoken_on.asc()),
        TalkQuote.start_sec.asc(),
    )
    with Session(engine) as session:
        found = session.scalars(stmt).all()
    return [
        TalkQuoteRow(
            event_key=row.event_key,
            video_id=row.video_id,
            start_sec=int(row.start_sec),
            direction=row.direction,
            channel_name=row.channel_name,
            channel_code=row.channel_code,
            spoken_on=row.spoken_on,
            subject=row.subject,
            quote=row.quote,
            video_title=row.video_title,
            video_url=row.video_url,
            crawled_at=row.crawled_at,
        )
        for row in found
    ]


def get_talk_schedule() -> TalkScheduleRow | None:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = select(TalkSchedule).where(TalkSchedule.id == TALK_SCHEDULE_ID)
    with Session(engine) as session:
        row = session.scalar(stmt)
    if row is None:
        return None
    return TalkScheduleRow(next_run_at=row.next_run_at, last_run_at=row.last_run_at)


def save_talk_schedule(next_run_at: datetime, last_run_at: datetime) -> None:
    engine = _current_engine()
    _ensure_schema(engine)
    statement = _talk_schedule_upsert()
    params = {
        "id": TALK_SCHEDULE_ID,
        "next_run_at": next_run_at,
        "last_run_at": last_run_at,
    }
    with Session(engine) as session:
        session.execute(statement, params)
        session.commit()


def upsert_daily_snapshot(kind: str, snapshot_date: date, payload: dict, crawled_at: datetime) -> None:
    engine = _current_engine()
    _ensure_schema(engine)
    statement = _daily_upsert()
    params = {
        "kind": kind,
        "snapshot_date": snapshot_date,
        "payload": payload,
        "crawled_at": crawled_at,
    }
    with Session(engine) as session:
        session.execute(statement, params)
        session.commit()


def latest_daily_snapshot(kind: str) -> DailySnapshotRow | None:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(DailySnapshot)
        .where(DailySnapshot.kind == kind)
        .order_by(DailySnapshot.snapshot_date.desc())
        .limit(1)
    )
    with Session(engine) as session:
        row = session.scalar(stmt)
    return _daily_snapshot_row(row)


def list_daily_dates(kind: str) -> list[date]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(DailySnapshot.snapshot_date)
        .where(DailySnapshot.kind == kind)
        .order_by(DailySnapshot.snapshot_date.desc())
    )
    with Session(engine) as session:
        return list(session.scalars(stmt).all())


def get_daily_snapshot(kind: str, snapshot_date: date) -> DailySnapshotRow | None:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = select(DailySnapshot).where(
        DailySnapshot.kind == kind,
        DailySnapshot.snapshot_date == snapshot_date,
    )
    with Session(engine) as session:
        row = session.scalar(stmt)
    return _daily_snapshot_row(row)


def save_registered_price_watch(
    spid: int,
    strong: int,
    registered_at: datetime,
    next_run_at: datetime,
    last_run_at: datetime,
    last_current_text: str | None,
    points: list[tuple[str, int]],
    crawled_at: datetime,
    image_urls: list[str],
) -> None:
    engine = _current_engine()
    _ensure_schema(engine)
    watch = _price_watch_upsert()
    point_stmt = _price_point_upsert()
    with Session(engine) as session:
        if points:
            _write_price_points(session, point_stmt, spid, strong, points, crawled_at)
        session.execute(
            watch,
            {
                "spid": spid,
                "strong": strong,
                "registered_at": registered_at,
                "next_run_at": next_run_at,
                "last_run_at": last_run_at,
                "last_current_text": last_current_text,
                "image_urls": image_urls,
            },
        )
        if points:
            _record_price_move(session, spid, strong, points, crawled_at)
        session.commit()


def save_price_watch_run(
    spid: int,
    strong: int,
    next_run_at: datetime,
    last_run_at: datetime,
    last_current_text: str | None,
    points: list[tuple[str, int]],
    crawled_at: datetime,
    image_urls: list[str],
) -> None:
    engine = _current_engine()
    _ensure_schema(engine)
    point_stmt = _price_point_upsert()
    with Session(engine) as session:
        _write_price_points(session, point_stmt, spid, strong, points, crawled_at)
        result = session.execute(
            update(PriceWatch)
            .where(PriceWatch.spid == spid, PriceWatch.strong == strong)
            .values(
                next_run_at=next_run_at,
                last_run_at=last_run_at,
                last_current_text=last_current_text,
                image_urls=image_urls,
            )
        )
        if result.rowcount != 1:
            session.rollback()
            raise RuntimeError("시세 알림 행을 갱신하지 못했습니다.")
        _record_price_move(session, spid, strong, points, crawled_at)
        session.commit()


def insert_forecast(
    spid: int,
    strong: int,
    signal: str,
    score: Decimal | None,
    factors: list,
    created_at: datetime,
    detail: dict | None = None,
) -> None:
    engine = _current_engine()
    _ensure_schema(engine)
    with Session(engine) as session:
        forecast = Forecast(
            spid=spid,
            strong=strong,
            signal=signal,
            score=score,
            factors=factors,
            created_at=created_at,
            detail=detail,
        )
        session.add(forecast)
        session.commit()


def list_forecasts(spid: int, strong: int, limit: int = 5) -> list[ForecastRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(Forecast)
        .where(Forecast.spid == spid, Forecast.strong == strong)
        .order_by(Forecast.created_at.desc(), Forecast.id.desc())
        .limit(limit)
    )
    with Session(engine) as session:
        found = session.scalars(stmt).all()
    return [
        ForecastRow(
            signal=row.signal,
            score=row.score,
            factors=list(row.factors) if isinstance(row.factors, list) else [],
            created_at=row.created_at,
            detail=dict(row.detail) if isinstance(row.detail, dict) else None,
        )
        for row in found
    ]


def list_due_price_watches(now: datetime) -> list[DuePriceWatch]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(PriceWatch.spid, PriceWatch.strong)
        .where(PriceWatch.next_run_at <= now)
        .order_by(PriceWatch.spid.asc(), PriceWatch.strong.asc())
    )
    with Session(engine) as session:
        rows = session.execute(stmt).all()
    return [DuePriceWatch(spid=int(spid), strong=int(strong)) for spid, strong in rows]


def list_price_watches() -> list[PriceWatchRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    with Session(engine) as session:
        watches = session.scalars(
            select(PriceWatch).order_by(PriceWatch.registered_at.desc(), PriceWatch.spid.asc())
        ).all()
        return _load_price_watch_rows(session, watches)


def get_price_watch(spid: int, strong: int) -> PriceWatchRow | None:
    engine = _current_engine()
    _ensure_schema(engine)
    with Session(engine) as session:
        watch = session.scalars(
            select(PriceWatch).where(PriceWatch.spid == spid, PriceWatch.strong == strong)
        ).first()
        if watch is None:
            return None
        return _load_price_watch_rows(session, [watch])[0]


def _load_price_watch_rows(session: Session, watches: list[PriceWatch]) -> list[PriceWatchRow]:
    if not watches:
        return []
    names = {
        int(spid): name
        for spid, name in session.execute(
            select(Card.spid, Card.name).where(Card.spid.in_([watch.spid for watch in watches]))
        ).all()
    }
    keys = [(watch.spid, watch.strong) for watch in watches]
    point_rows = session.scalars(
        select(PricePoint).where(tuple_(PricePoint.spid, PricePoint.strong).in_(keys))
    ).all()
    players = {
        (int(spid), int(strong)): (photo_url, season, card_meta)
        for spid, strong, photo_url, season, card_meta in session.execute(
            select(
                Player.spid,
                Player.strong,
                Player.photo_url,
                Player.season,
                Player.card_meta,
            ).where(tuple_(Player.spid, Player.strong).in_(keys))
        ).all()
    }
    grouped: dict[tuple[int, int], list[PricePointRow]] = {}
    for point in point_rows:
        grouped.setdefault((int(point.spid), int(point.strong)), []).append(
            PricePointRow(label=point.label, value=int(point.value), crawled_at=point.crawled_at)
        )
    listed = []
    for watch in watches:
        points = tuple(
            sorted(
                grouped.get((int(watch.spid), int(watch.strong)), []),
                key=lambda point: (point.crawled_at, point.label),
                reverse=True,
            )
        )
        photo_url, season, card_meta = players.get(
            (int(watch.spid), int(watch.strong)),
            (None, None, None),
        )
        listed.append(
            PriceWatchRow(
                spid=int(watch.spid),
                strong=int(watch.strong),
                name=names.get(int(watch.spid), str(watch.spid)),
                registered_at=watch.registered_at,
                next_run_at=watch.next_run_at,
                last_run_at=watch.last_run_at,
                last_current_text=watch.last_current_text,
                image_urls=_stored_urls(watch.image_urls),
                points=points,
                photo_url=photo_url if isinstance(photo_url, str) and photo_url else None,
                season=season if isinstance(season, str) and season else None,
                card_meta=dict(card_meta) if isinstance(card_meta, dict) else None,
            )
        )
    return listed


def list_price_judgments() -> list[PriceJudgmentRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(PriceJudgment, Card.name)
        .outerjoin(Card, Card.spid == PriceJudgment.spid)
        .order_by(
            PriceJudgment.judged_at.desc(),
            PriceJudgment.spid.asc(),
            PriceJudgment.strong.asc(),
            PriceJudgment.label.asc(),
        )
    )
    with Session(engine) as session:
        found = session.execute(stmt).all()
    return [
        PriceJudgmentRow(
            spid=int(row.spid),
            strong=int(row.strong),
            name=name if isinstance(name, str) and name else str(row.spid),
            label=row.label,
            verdict=row.verdict,
            previous_label=row.previous_label,
            current_value=_optional_int(row.current_value),
            previous_value=_optional_int(row.previous_value),
            pct=row.pct,
            judged_at=row.judged_at,
        )
        for row, name in found
    ]


def list_price_judgments_for(spid: int, strong: int) -> list[PriceJudgmentRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(PriceJudgment, Card.name)
        .outerjoin(Card, Card.spid == PriceJudgment.spid)
        .where(PriceJudgment.spid == spid, PriceJudgment.strong == strong)
        .order_by(PriceJudgment.judged_at.desc(), PriceJudgment.label.asc())
    )
    with Session(engine) as session:
        found = session.execute(stmt).all()
    return [
        PriceJudgmentRow(
            spid=int(row.spid),
            strong=int(row.strong),
            name=name if isinstance(name, str) and name else str(row.spid),
            label=row.label,
            verdict=row.verdict,
            previous_label=row.previous_label,
            current_value=_optional_int(row.current_value),
            previous_value=_optional_int(row.previous_value),
            pct=row.pct,
            judged_at=row.judged_at,
        )
        for row, name in found
    ]


def ensure_app_user(user_id: int) -> None:
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    if user_id < 1:
        raise ValueError("user_id는 1 이상이어야 합니다.")
    engine = _current_engine()
    _ensure_schema(engine)
    statement = sqlite_insert(AppUser).values(
        id=bindparam("id", type_=AppUser.id.type),
        subscribed=bindparam("subscribed", type_=AppUser.subscribed.type),
    ).on_conflict_do_nothing(index_elements=[AppUser.id])
    with Session(engine) as session:
        session.execute(statement, {"id": user_id, "subscribed": False})
        session.commit()


def set_user_subscribed(user_id: int, subscribed: bool) -> None:
    if user_id < 1:
        raise ValueError("user_id는 1 이상이어야 합니다.")
    engine = _current_engine()
    _ensure_schema(engine)
    with Session(engine) as session:
        result = session.execute(
            update(AppUser).where(AppUser.id == user_id).values(subscribed=subscribed)
        )
        if result.rowcount != 1:
            session.rollback()
            raise RuntimeError("사용자를 찾지 못했습니다.")
        session.commit()


def list_user_alerts(user_id: int) -> list[AlertInboxRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(PriceAlert, Card.name)
        .join(AlertInbox, AlertInbox.alert_id == PriceAlert.id)
        .outerjoin(Card, Card.spid == PriceAlert.spid)
        .where(AlertInbox.user_id == user_id)
        .order_by(PriceAlert.created_at.desc(), PriceAlert.id.desc())
    )
    with Session(engine) as session:
        found = session.execute(stmt).all()
    return [_alert_inbox_row(alert, name) for alert, name in found]


def list_price_alerts() -> list[AlertInboxRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(PriceAlert, Card.name)
        .outerjoin(Card, Card.spid == PriceAlert.spid)
        .order_by(PriceAlert.created_at.desc(), PriceAlert.id.desc())
    )
    with Session(engine) as session:
        found = session.execute(stmt).all()
    return [_alert_inbox_row(alert, name) for alert, name in found]


def list_price_alerts_for(spid: int, strong: int) -> list[AlertInboxRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(PriceAlert, Card.name)
        .outerjoin(Card, Card.spid == PriceAlert.spid)
        .where(PriceAlert.spid == spid, PriceAlert.strong == strong)
        .order_by(PriceAlert.created_at.desc(), PriceAlert.id.desc())
    )
    with Session(engine) as session:
        found = session.execute(stmt).all()
    return [_alert_inbox_row(alert, name) for alert, name in found]


def list_player_grades(spid: int) -> list[PlayerRow]:
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = select(Player).where(Player.spid == spid).order_by(Player.strong.asc())
    with Session(engine) as session:
        rows = session.scalars(stmt).all()
        return [_player_to_row(row) for row in rows]


def list_player_grades_for_spids(spids: list[int]) -> list[PlayerRow]:
    if not spids:
        return []
    engine = _current_engine()
    _ensure_schema(engine)
    stmt = (
        select(
            Player.spid,
            Player.name,
            Player.season,
            Player.strong,
            Player.price,
            Player.photo_url,
            Player.crawled_at,
        )
        .where(Player.spid.in_(spids))
        .order_by(Player.spid.asc(), Player.strong.asc())
    )
    with Session(engine) as session:
        rows = session.execute(stmt).all()
        return [_tuple_to_player_row(row) for row in rows]


def _bind_engine(url: str) -> Engine:
    global _engine, _engine_source_url
    with _engine_lock:
        if _engine is not None and _engine_source_url == url:
            return _engine
        engine = create_engine(_sqlalchemy_url(url))
        previous = _engine
        _engine = engine
        _engine_source_url = url
    if previous is not None:
        previous.dispose()
    return engine


def _current_engine() -> Engine:
    database_url()
    if _engine is None:
        raise RuntimeError("SQLAlchemy engine was not initialized")
    return _engine


def _sqlalchemy_url(url: str) -> str:
    if url.startswith("sqlite:///"):
        url_path = Path(url[10:])
        if not url_path.is_absolute():
            url_path = Path(__file__).resolve().parents[1] / url_path
        url_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{url_path}"
    if url.startswith("postgresql+psycopg://"):
        return url
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def _upsert_statement():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(Player).values(
        spid=bindparam("spid", type_=Player.spid.type),
        name=bindparam("name", type_=Player.name.type),
        season=bindparam("season", type_=Player.season.type),
        strong=bindparam("strong", type_=Player.strong.type),
        price=bindparam("price", type_=Player.price.type),
        photo_url=bindparam("photo_url", type_=Player.photo_url.type),
        card_meta=bindparam("card_meta", type_=Player.card_meta.type),
        crawled_at=bindparam("crawled_at", type_=Player.crawled_at.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[Player.spid, Player.strong],
        set_={
            "name": insert_stmt.excluded.name,
            "season": insert_stmt.excluded.season,
            "price": insert_stmt.excluded.price,
            "photo_url": insert_stmt.excluded.photo_url,
            "card_meta": insert_stmt.excluded.card_meta,
            "crawled_at": insert_stmt.excluded.crawled_at,
        },
    )


def _card_params(card: PlayerRow) -> dict[str, object]:
    return {
        "spid": card.spid,
        "name": card.name,
        "season": card.season,
        "strong": card.strong,
        "price": card.price,
        "photo_url": card.photo_url,
        "card_meta": card.card_meta,
        "crawled_at": card.crawled_at,
    }


def _order_by(sort: str, order: str):
    column = _SORT_COLUMNS.get(sort, Player.price)
    primary = nulls_last(column.asc() if order == "asc" else column.desc())
    if column is Player.name:
        return (
            primary,
            nulls_last(Player.season.asc()),
            nulls_last(Player.price.desc()),
        )
    if column is Player.season:
        return (
            primary,
            Player.name.asc(),
            nulls_last(Player.price.desc()),
        )
    return (
        primary,
        Player.name.asc(),
        nulls_last(Player.season.asc()),
    )


def _existing_keys(session: Session, cards: list[PlayerRow]) -> set[tuple[int, int]]:
    keys = [(card.spid, card.strong) for card in cards]
    found = session.execute(
        select(Player.spid, Player.strong).where(tuple_(Player.spid, Player.strong).in_(keys))
    ).all()
    return {(int(row.spid), int(row.strong)) for row in found}


def _daily_snapshot_row(row: DailySnapshot | None) -> DailySnapshotRow | None:
    if row is None:
        return None
    return DailySnapshotRow(
        kind=row.kind,
        snapshot_date=row.snapshot_date,
        payload=row.payload or {},
        crawled_at=row.crawled_at,
    )


def _alert_inbox_row(alert: PriceAlert, name: str | None) -> AlertInboxRow:
    return AlertInboxRow(
        spid=int(alert.spid),
        strong=int(alert.strong),
        name=name if isinstance(name, str) and name else str(alert.spid),
        direction=alert.direction,
        label=alert.label,
        current_value=_optional_int(alert.current_value),
        previous_value=_optional_int(alert.previous_value),
        pct=alert.pct,
        created_at=alert.created_at,
    )


def _player_to_row(player: Player) -> PlayerRow:
    return PlayerRow(
        spid=int(player.spid),
        name=player.name,
        season=player.season,
        strong=int(player.strong),
        price=_price_to_int(player.price),
        photo_url=player.photo_url,
        card_meta=player.card_meta,
        crawled_at=player.crawled_at,
    )


def _tuple_to_player_row(row: tuple) -> PlayerRow:
    """Convert a tuple from a column-select query to PlayerRow (without card_meta)."""
    return PlayerRow(
        spid=int(row[0]),
        name=row[1],
        season=row[2],
        strong=int(row[3]),
        price=_price_to_int(row[4]),
        photo_url=row[5],
        card_meta=None,
        crawled_at=row[6],
    )


def _ensure_schema(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    _repair_sqlite_forecast_id(engine)
    _ensure_forecast_detail_column(engine)


def _ensure_forecast_detail_column(engine: Engine) -> None:
    # create_all은 이미 있는 테이블에 새 칼럼을 더하지 않으므로 직접 더한다.
    columns = [column["name"] for column in inspect(engine).get_columns("forecasts")]
    if "detail" in columns:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE forecasts ADD COLUMN detail JSON"))


def _repair_sqlite_forecast_id(engine: Engine) -> None:
    # SQLite는 INTEGER PRIMARY KEY만 비운 id에 번호를 넣는다. BIGINT면 저장이 실패한다.
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as conn:
        info = conn.execute(text("PRAGMA table_info(forecasts)")).fetchall()
        if not info:
            return
        id_type = next((str(row[2]).upper() for row in info if row[1] == "id"), "")
        if id_type == "INTEGER":
            return
        conn.execute(
            text(
                """
                CREATE TABLE forecasts_rowid (
                    id INTEGER NOT NULL PRIMARY KEY,
                    spid BIGINT NOT NULL,
                    strong INTEGER NOT NULL,
                    signal TEXT NOT NULL,
                    score NUMERIC,
                    factors JSON NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO forecasts_rowid (
                    id, spid, strong, signal, score, factors, created_at
                )
                SELECT id, spid, strong, signal, score, factors, created_at
                FROM forecasts
                """
            )
        )
        conn.execute(text("DROP TABLE forecasts"))
        conn.execute(text("ALTER TABLE forecasts_rowid RENAME TO forecasts"))


def _stored_urls(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _stored_interpretation(value: object) -> dict | None:
    if isinstance(value, dict):
        return value
    return None


def _price_to_int(value: Decimal | int | None) -> int | None:
    if value is None:
        return None
    return int(value)


def load_env_file() -> None:
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _execute_chunks(engine: Engine, statement, params: list[dict]) -> None:
    with Session(engine) as session:
        for start in range(0, len(params), _INSERT_CHUNK):
            session.execute(statement, params[start : start + _INSERT_CHUNK])
        session.commit()


def _write_price_points(session: Session, statement, spid: int, strong: int, points, crawled_at: datetime) -> None:
    if not points:
        raise RuntimeError("시세 포인트가 비어 있습니다.")
    session.execute(
        statement,
        [
            {
                "spid": spid,
                "strong": strong,
                "label": label,
                "value": value,
                "crawled_at": crawled_at,
            }
            for label, value in points
        ],
    )


def _season_upsert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(Season).values(
        season_id=bindparam("season_id", type_=Season.season_id.type),
        class_name=bindparam("class_name", type_=Season.class_name.type),
        season_img=bindparam("season_img", type_=Season.season_img.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[Season.season_id],
        set_={
            "class_name": insert_stmt.excluded.class_name,
            "season_img": insert_stmt.excluded.season_img,
        },
    )


def _card_upsert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(Card).values(
        spid=bindparam("spid", type_=Card.spid.type),
        name=bindparam("name", type_=Card.name.type),
        season_id=bindparam("season_id", type_=Card.season_id.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[Card.spid],
        set_={
            "name": insert_stmt.excluded.name,
            "season_id": insert_stmt.excluded.season_id,
        },
    )


def _notice_upsert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(Notice).values(
        source_url=bindparam("source_url", type_=Notice.source_url.type),
        title=bindparam("title", type_=Notice.title.type),
        posted_at=bindparam("posted_at", type_=Notice.posted_at.type),
        body=bindparam("body", type_=Notice.body.type),
        images=bindparam("images", type_=Notice.images.type),
        interpretation=bindparam("interpretation", type_=Notice.interpretation.type),
        crawled_at=bindparam("crawled_at", type_=Notice.crawled_at.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[Notice.source_url],
        set_={
            "body": insert_stmt.excluded.body,
            "images": insert_stmt.excluded.images,
            "crawled_at": insert_stmt.excluded.crawled_at,
            "interpretation": func.coalesce(
                insert_stmt.excluded.interpretation,
                Notice.interpretation,
            ),
        },
    )


def _notice_schedule_upsert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(NoticeSchedule).values(
        id=bindparam("id", type_=NoticeSchedule.id.type),
        next_run_at=bindparam("next_run_at", type_=NoticeSchedule.next_run_at.type),
        last_run_at=bindparam("last_run_at", type_=NoticeSchedule.last_run_at.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[NoticeSchedule.id],
        set_={
            "next_run_at": insert_stmt.excluded.next_run_at,
            "last_run_at": insert_stmt.excluded.last_run_at,
        },
    )


def _talk_event_upsert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(TalkEvent).values(
        event_key=bindparam("event_key", type_=TalkEvent.event_key.type),
        kind=bindparam("kind", type_=TalkEvent.kind.type),
        event_on=bindparam("event_on", type_=TalkEvent.event_on.type),
        title=bindparam("title", type_=TalkEvent.title.type),
        detail=bindparam("detail", type_=TalkEvent.detail.type),
        expected=bindparam("expected", type_=TalkEvent.expected.type),
        source_name=bindparam("source_name", type_=TalkEvent.source_name.type),
        source_url=bindparam("source_url", type_=TalkEvent.source_url.type),
        index_from=bindparam("index_from", type_=TalkEvent.index_from.type),
        index_to=bindparam("index_to", type_=TalkEvent.index_to.type),
        index_pct=bindparam("index_pct", type_=TalkEvent.index_pct.type),
        crawled_at=bindparam("crawled_at", type_=TalkEvent.crawled_at.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[TalkEvent.event_key],
        set_={
            "kind": insert_stmt.excluded.kind,
            "event_on": insert_stmt.excluded.event_on,
            "title": insert_stmt.excluded.title,
            "detail": insert_stmt.excluded.detail,
            "expected": insert_stmt.excluded.expected,
            "source_name": insert_stmt.excluded.source_name,
            "source_url": insert_stmt.excluded.source_url,
            "index_from": insert_stmt.excluded.index_from,
            "index_to": insert_stmt.excluded.index_to,
            "index_pct": insert_stmt.excluded.index_pct,
            "crawled_at": insert_stmt.excluded.crawled_at,
        },
    )


def _talk_quote_upsert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(TalkQuote).values(
        event_key=bindparam("event_key", type_=TalkQuote.event_key.type),
        video_id=bindparam("video_id", type_=TalkQuote.video_id.type),
        start_sec=bindparam("start_sec", type_=TalkQuote.start_sec.type),
        direction=bindparam("direction", type_=TalkQuote.direction.type),
        channel_name=bindparam("channel_name", type_=TalkQuote.channel_name.type),
        channel_code=bindparam("channel_code", type_=TalkQuote.channel_code.type),
        spoken_on=bindparam("spoken_on", type_=TalkQuote.spoken_on.type),
        subject=bindparam("subject", type_=TalkQuote.subject.type),
        quote=bindparam("quote", type_=TalkQuote.quote.type),
        video_title=bindparam("video_title", type_=TalkQuote.video_title.type),
        video_url=bindparam("video_url", type_=TalkQuote.video_url.type),
        crawled_at=bindparam("crawled_at", type_=TalkQuote.crawled_at.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[TalkQuote.event_key, TalkQuote.video_id, TalkQuote.start_sec, TalkQuote.direction],
        set_={
            "channel_name": insert_stmt.excluded.channel_name,
            "channel_code": insert_stmt.excluded.channel_code,
            "spoken_on": insert_stmt.excluded.spoken_on,
            "subject": insert_stmt.excluded.subject,
            "quote": insert_stmt.excluded.quote,
            "video_title": insert_stmt.excluded.video_title,
            "video_url": insert_stmt.excluded.video_url,
            "crawled_at": insert_stmt.excluded.crawled_at,
        },
    )


def _talk_schedule_upsert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(TalkSchedule).values(
        id=bindparam("id", type_=TalkSchedule.id.type),
        next_run_at=bindparam("next_run_at", type_=TalkSchedule.next_run_at.type),
        last_run_at=bindparam("last_run_at", type_=TalkSchedule.last_run_at.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[TalkSchedule.id],
        set_={
            "next_run_at": insert_stmt.excluded.next_run_at,
            "last_run_at": insert_stmt.excluded.last_run_at,
        },
    )


def _daily_upsert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(DailySnapshot).values(
        kind=bindparam("kind", type_=DailySnapshot.kind.type),
        snapshot_date=bindparam("snapshot_date", type_=DailySnapshot.snapshot_date.type),
        payload=bindparam("payload", type_=DailySnapshot.payload.type),
        crawled_at=bindparam("crawled_at", type_=DailySnapshot.crawled_at.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[DailySnapshot.kind, DailySnapshot.snapshot_date],
        set_={
            "payload": insert_stmt.excluded.payload,
            "crawled_at": insert_stmt.excluded.crawled_at,
        },
    )


def _price_watch_upsert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(PriceWatch).values(
        spid=bindparam("spid", type_=PriceWatch.spid.type),
        strong=bindparam("strong", type_=PriceWatch.strong.type),
        registered_at=bindparam("registered_at", type_=PriceWatch.registered_at.type),
        next_run_at=bindparam("next_run_at", type_=PriceWatch.next_run_at.type),
        last_run_at=bindparam("last_run_at", type_=PriceWatch.last_run_at.type),
        last_current_text=bindparam("last_current_text", type_=PriceWatch.last_current_text.type),
        image_urls=bindparam("image_urls", type_=PriceWatch.image_urls.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[PriceWatch.spid, PriceWatch.strong],
        set_={
            "registered_at": insert_stmt.excluded.registered_at,
            "next_run_at": insert_stmt.excluded.next_run_at,
            "last_run_at": insert_stmt.excluded.last_run_at,
            "last_current_text": insert_stmt.excluded.last_current_text,
            "image_urls": insert_stmt.excluded.image_urls,
        },
    )


def _price_point_upsert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(PricePoint).values(
        spid=bindparam("spid", type_=PricePoint.spid.type),
        strong=bindparam("strong", type_=PricePoint.strong.type),
        label=bindparam("label", type_=PricePoint.label.type),
        value=bindparam("value", type_=PricePoint.value.type),
        crawled_at=bindparam("crawled_at", type_=PricePoint.crawled_at.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[PricePoint.spid, PricePoint.strong, PricePoint.label],
        set_={
            "value": insert_stmt.excluded.value,
            "crawled_at": insert_stmt.excluded.crawled_at,
        },
    )


def _record_price_move(
    session: Session,
    spid: int,
    strong: int,
    points: list[tuple[str, int]],
    fetched_at: datetime,
) -> None:
    move = judge_price_move(points, fetched_at)
    if move.label is None:
        return
    session.execute(
        _price_judgment_upsert(),
        {
            "spid": spid,
            "strong": strong,
            "label": move.label,
            "verdict": move.verdict,
            "previous_label": move.previous_label,
            "current_value": move.current_value,
            "previous_value": move.previous_value,
            "pct": move.pct,
            "judged_at": fetched_at,
        },
    )
    key = price_alert_key(spid, strong, move.verdict, move.label)
    if key is None or not should_open_price_alert(key, _stored_alert_keys(session, key)):
        return
    inserted = session.execute(
        _price_alert_insert(),
        {
            "spid": key.spid,
            "strong": key.strong,
            "direction": key.direction,
            "label": key.label,
            "current_value": move.current_value,
            "previous_value": move.previous_value,
            "pct": move.pct,
            "created_at": fetched_at,
        },
    ).scalar_one_or_none()
    if inserted is None:
        return
    _deliver_alert(session, int(inserted))


def _stored_alert_keys(session: Session, key: PriceAlertKey | None) -> set[PriceAlertKey]:
    if key is None:
        return set()
    found = session.scalar(
        select(PriceAlert.id).where(
            PriceAlert.spid == key.spid,
            PriceAlert.strong == key.strong,
            PriceAlert.direction == key.direction,
            PriceAlert.label == key.label,
        )
    )
    if found is None:
        return set()
    return {key}


def _deliver_alert(session: Session, alert_id: int) -> None:
    user_ids = session.scalars(select(AppUser.id).where(AppUser.subscribed.is_(True))).all()
    if not user_ids:
        return
    for user_id in user_ids:
        inbox = AlertInbox(user_id=int(user_id), alert_id=alert_id)
        session.add(inbox)


def _optional_int(value: int | None) -> int | None:
    if value is None:
        return None
    return int(value)


def _price_judgment_upsert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(PriceJudgment).values(
        spid=bindparam("spid", type_=PriceJudgment.spid.type),
        strong=bindparam("strong", type_=PriceJudgment.strong.type),
        label=bindparam("label", type_=PriceJudgment.label.type),
        verdict=bindparam("verdict", type_=PriceJudgment.verdict.type),
        previous_label=bindparam("previous_label", type_=PriceJudgment.previous_label.type),
        current_value=bindparam("current_value", type_=PriceJudgment.current_value.type),
        previous_value=bindparam("previous_value", type_=PriceJudgment.previous_value.type),
        pct=bindparam("pct", type_=PriceJudgment.pct.type),
        judged_at=bindparam("judged_at", type_=PriceJudgment.judged_at.type),
    )
    return insert_stmt.on_conflict_do_update(
        index_elements=[PriceJudgment.spid, PriceJudgment.strong, PriceJudgment.label],
        set_={
            "verdict": insert_stmt.excluded.verdict,
            "previous_label": insert_stmt.excluded.previous_label,
            "current_value": insert_stmt.excluded.current_value,
            "previous_value": insert_stmt.excluded.previous_value,
            "pct": insert_stmt.excluded.pct,
            "judged_at": insert_stmt.excluded.judged_at,
        },
    )


def _price_alert_insert():
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert_stmt = sqlite_insert(PriceAlert).values(
        spid=bindparam("spid", type_=PriceAlert.spid.type),
        strong=bindparam("strong", type_=PriceAlert.strong.type),
        direction=bindparam("direction", type_=PriceAlert.direction.type),
        label=bindparam("label", type_=PriceAlert.label.type),
        current_value=bindparam("current_value", type_=PriceAlert.current_value.type),
        previous_value=bindparam("previous_value", type_=PriceAlert.previous_value.type),
        pct=bindparam("pct", type_=PriceAlert.pct.type),
        created_at=bindparam("created_at", type_=PriceAlert.created_at.type),
    )
    return insert_stmt.on_conflict_do_nothing(
        index_elements=[PriceAlert.spid, PriceAlert.strong, PriceAlert.direction, PriceAlert.label]
    ).returning(PriceAlert.id)

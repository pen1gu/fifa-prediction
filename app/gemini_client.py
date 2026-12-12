import base64
import json
import logging
import os
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from app.db import load_env_file

DEFAULT_MODEL = "gemini-3.5-flash"
_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_TIMEOUT = 90.0
_CLASSIFY_TIMEOUT = 45.0
# 429·503은 두 번까지 다시 보낸다.
_RETRY_STATUSES = frozenset({429, 503})
_RETRY_DELAYS = (2.0, 5.0)
_sleep = time.sleep
logger = logging.getLogger(__name__)
_MAX_NOTICE_IMAGES = 6
_MAX_IMAGE_BYTES = 4_000_000
_EXTENSION_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}
_EVENT_FIELDS = (
    "rule_id",
    "incident_key",
    "source_tier",
    "influence",
    "relevance",
    "observed_at",
    "valid_until",
    "effective_at",
    "is_ad",
    "evidence",
    "source_label",
)
_STRING_FIELDS = (
    "rule_id",
    "incident_key",
    "source_tier",
    "influence",
    "relevance",
    "evidence",
    "source_label",
)
_TIME_FIELDS = ("observed_at", "valid_until", "effective_at")
# 사용자에게 보여 줄 풀어쓴 근거. 점수 계산에는 쓰이지 않는다.
_DETAIL_FIELDS = ("explanation", "impact", "source_quote")
_MAX_RISKS = 5
_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "events": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "rule_id": {"type": "STRING"},
                    "incident_key": {"type": "STRING"},
                    "source_tier": {"type": "STRING"},
                    "influence": {"type": "STRING"},
                    "relevance": {"type": "STRING"},
                    "observed_at": {"type": "STRING", "nullable": True},
                    "valid_until": {"type": "STRING", "nullable": True},
                    "effective_at": {"type": "STRING", "nullable": True},
                    "is_ad": {"type": "BOOLEAN"},
                    "evidence": {"type": "STRING"},
                    "source_label": {"type": "STRING"},
                    "explanation": {"type": "STRING"},
                    "impact": {"type": "STRING"},
                    "source_quote": {"type": "STRING"},
                },
                "required": list(_EVENT_FIELDS) + list(_DETAIL_FIELDS),
            },
        },
        "summary": {"type": "STRING"},
        "risks": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["events", "summary", "risks"],
}
_NOTICE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "summary": {"type": "STRING"},
        "periods": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "label": {"type": "STRING"},
                    "start": {"type": "STRING", "nullable": True},
                    "end": {"type": "STRING", "nullable": True},
                },
                "required": ["label", "start", "end"],
            },
        },
        "items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "name": {"type": "STRING"},
                    "per": {"type": "STRING"},
                    "reward": {"type": "STRING"},
                },
                "required": ["name", "per", "reward"],
            },
        },
    },
    "required": ["summary", "periods", "items"],
}


class EventList(list):
    """분류된 이벤트 목록. analysis에 종합 의견·위험을 담는다."""

    analysis: dict

    def __init__(self, items=(), analysis: dict | None = None):
        super().__init__(items)
        self.analysis = analysis if analysis is not None else {}


class GeminiError(Exception):
    pass


class GeminiConfigError(GeminiError):
    pass


class GeminiRequestError(GeminiError):
    pass


class GeminiQuotaError(GeminiRequestError):
    pass


class GeminiBusyError(GeminiRequestError):
    pass


class GeminiTimeoutError(GeminiRequestError):
    pass


# gemini-3.5-flash-lite는 thinkingBudget 0을 400으로 거절하므로 이 모델에는 보내지 않는다.
_NO_THINKING_BUDGET_MODELS = ("gemini-3.5-flash-lite", "gemini-flash-lite-latest")


def _generation_config(model: str, schema: dict) -> dict:
    config: dict = {"responseMimeType": "application/json", "responseSchema": schema}
    if model not in _NO_THINKING_BUDGET_MODELS:
        config["thinkingConfig"] = {"thinkingBudget": 0}
    return config


def classify_events(prompt: str) -> list[dict]:
    load_env_file()
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiConfigError("GEMINI_API_KEY가 없습니다.")
    model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": _generation_config(model, _RESPONSE_SCHEMA),
    }
    return parse_events(_post_with_retry(_ENDPOINT.format(model=model), api_key, body))


def _post_with_retry(url: str, api_key: str, body: dict, timeout: float = _CLASSIFY_TIMEOUT) -> dict:
    attempts = len(_RETRY_DELAYS) + 1
    for attempt in range(1, attempts + 1):
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.post(url, headers={"x-goog-api-key": api_key}, json=body)
                response.raise_for_status()
                return response.json()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            logger.warning("Gemini status=%s attempt=%s/%s", status, attempt, attempts)
            if status not in _RETRY_STATUSES:
                raise GeminiRequestError("Gemini 응답을 받지 못했습니다.") from exc
            failure: GeminiRequestError = (
                GeminiQuotaError("Gemini 한도를 넘었습니다.")
                if status == 429
                else GeminiBusyError("Gemini가 혼잡합니다.")
            )
            cause: Exception = exc
        except httpx.TransportError as exc:
            # 시간 초과와 연결 오류도 같은 재시도 횟수 안에서 다시 보낸다.
            logger.warning("Gemini 연결 실패 error=%s attempt=%s/%s", type(exc).__name__, attempt, attempts)
            failure = GeminiTimeoutError("Gemini 응답이 늦습니다.")
            cause = exc
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Gemini 요청 실패 attempt=%s error=%s", attempt, type(exc).__name__)
            raise GeminiRequestError("Gemini 응답을 받지 못했습니다.") from exc
        if attempt == attempts:
            raise failure from cause
        _sleep(_RETRY_DELAYS[attempt - 1])
    raise GeminiRequestError("Gemini 응답을 받지 못했습니다.")


def interpret_notice(
    *,
    title: str,
    posted_at: datetime | None,
    body: str,
    images: tuple[str, ...],
) -> dict:
    load_env_file()
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiConfigError("GEMINI_API_KEY가 없습니다.")
    model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            parts = [{"text": _notice_prompt(title, posted_at, body)}]
            parts.extend(_inline_images(client, images))
    except httpx.HTTPError as exc:
        raise GeminiRequestError("Gemini 응답을 받지 못했습니다.") from exc
    request = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": _generation_config(model, _NOTICE_SCHEMA),
    }
    # 503·429는 분류와 같은 횟수만큼 다시 보낸다. 한 번 실패로 해석을 비우지 않는다.
    payload = _post_with_retry(_ENDPOINT.format(model=model), api_key, request, _TIMEOUT)
    parsed = parse_interpretation(payload)
    return {
        "summary": parsed["summary"],
        "periods": parsed["periods"],
        "items": parsed["items"],
        "model": model,
        "interpreted_at": datetime.now(timezone.utc).isoformat(),
    }


def parse_events(payload: dict) -> list[dict]:
    if not isinstance(payload, dict):
        raise GeminiRequestError("Gemini 응답 형식이 아닙니다.")
    try:
        decoded = json.loads(_candidate_text(payload))
    except json.JSONDecodeError as exc:
        raise GeminiRequestError("Gemini 응답 JSON을 읽지 못했습니다.") from exc
    if not isinstance(decoded, dict):
        raise GeminiRequestError("Gemini 응답 형식이 아닙니다.")
    events = decoded.get("events")
    if not isinstance(events, list):
        raise GeminiRequestError("Gemini 응답에 events가 없습니다.")
    parsed = [_parse_event(event) for event in events]
    kept = [event for event in parsed if event is not None]
    if len(kept) != len(parsed):
        logger.warning("Gemini 이벤트 %s건을 읽지 못해 뺐습니다.", len(parsed) - len(kept))
    return EventList(kept, _parse_analysis(decoded))


def _parse_analysis(decoded: dict) -> dict:
    # 풀어쓴 근거는 덤이다. 빠지거나 모양이 달라도 분류 자체는 실패시키지 않는다.
    summary = decoded.get("summary")
    risks = decoded.get("risks")
    return {
        "summary": " ".join(summary.split()) if isinstance(summary, str) else "",
        "risks": [
            " ".join(item.split())
            for item in (risks if isinstance(risks, list) else [])
            if isinstance(item, str) and item.strip()
        ][:_MAX_RISKS],
    }


def parse_interpretation(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise GeminiRequestError("Gemini 응답 형식이 아닙니다.")
    try:
        decoded = json.loads(_candidate_text(payload))
    except json.JSONDecodeError as exc:
        raise GeminiRequestError("Gemini 응답 JSON을 읽지 못했습니다.") from exc
    if not isinstance(decoded, dict):
        raise GeminiRequestError("Gemini 응답 형식이 아닙니다.")
    for field in ("summary", "periods", "items"):
        if field not in decoded:
            raise GeminiRequestError("필수 필드가 없습니다.")
    if not isinstance(decoded["summary"], str):
        raise GeminiRequestError("필수 필드가 없습니다.")
    if not isinstance(decoded["periods"], list) or not isinstance(decoded["items"], list):
        raise GeminiRequestError("Gemini 응답 형식이 아닙니다.")
    return {
        "summary": decoded["summary"],
        "periods": [_parse_period(period) for period in decoded["periods"]],
        "items": [_parse_item(item) for item in decoded["items"]],
    }


def _candidate_text(payload: dict) -> str:
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise GeminiRequestError("Gemini 응답에 후보가 없습니다.")
    first = candidates[0]
    content = first.get("content") if isinstance(first, dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list) or not parts:
        raise GeminiRequestError("Gemini 응답이 비어 있습니다.")
    texts: list[str] = []
    for part in parts:
        if isinstance(part, dict) and isinstance(part.get("text"), str):
            texts.append(part["text"])
    text = "".join(texts).strip()
    if not text:
        raise GeminiRequestError("Gemini 응답이 비어 있습니다.")
    return text


def _parse_event(event: object) -> dict | None:
    # 규칙·출처·관련도가 없는 이벤트만 뺀다. 나머지 빠진 값은 기본값으로 채운다.
    if not isinstance(event, dict):
        return None
    for field in ("rule_id", "source_tier", "relevance"):
        value = event.get(field)
        if not isinstance(value, str) or value.strip() == "":
            return None
    parsed: dict = {}
    for field in _STRING_FIELDS:
        value = event.get(field)
        parsed[field] = value if isinstance(value, str) else ""
    if parsed["incident_key"].strip() == "":
        parsed["incident_key"] = parsed["rule_id"]
    if parsed["influence"].strip() == "":
        parsed["influence"] = "normal"
    for field in _TIME_FIELDS:
        value = event.get(field)
        parsed[field] = value if isinstance(value, str) else None
    ad = event.get("is_ad")
    parsed["is_ad"] = ad is True or (isinstance(ad, str) and ad.strip().lower() == "true")
    for field in _DETAIL_FIELDS:
        value = event.get(field)
        parsed[field] = " ".join(value.split()) if isinstance(value, str) else ""
    return {field: parsed[field] for field in _EVENT_FIELDS + _DETAIL_FIELDS}


def _notice_prompt(title: str, posted_at: datetime | None, body: str) -> str:
    posted = posted_at.isoformat() if posted_at is not None else "없음"
    return (
        "공지에서 판매 기간과 상점 구성을 해석한다. 출력은 summary, periods, items뿐이다.\n"
        "제목, 게시일, 본문, 첨부 이미지에 있는 내용만 쓴다.\n"
        "상점 판매 구성이 입력에 없으면 items에 넣지 않는다.\n"
        "10/29(목) 같은 날짜는 게시일과 요일로 연도를 정한다.\n"
        "판매 종료일과 사용 마감·대체 지급일을 기간 항목으로 나눈다.\n"
        "start와 end는 YYYY-MM-DD이거나 null이다.\n"
        f"제목: {title}\n"
        f"게시일: {posted}\n"
        f"본문:\n{body}"
    )


def _inline_images(client: httpx.Client, images: tuple[str, ...]) -> list[dict]:
    parts: list[dict] = []
    for url in images[:_MAX_NOTICE_IMAGES]:
        part = _inline_image(client, url)
        if part is not None:
            parts.append(part)
    return parts


def _inline_image(client: httpx.Client, url: str) -> dict | None:
    try:
        response = client.get(url, follow_redirects=True)
        response.raise_for_status()
    except httpx.HTTPError:
        # 다운로드에 실패한 이미지는 그 장만 빼고 해석한다.
        return None
    mime = _image_mime(response.headers.get("content-type", ""), url)
    if mime is None or len(response.content) > _MAX_IMAGE_BYTES:
        return None
    encoded = base64.b64encode(response.content).decode("ascii")
    return {"inlineData": {"mimeType": mime, "data": encoded}}


def _image_mime(content_type: str, url: str) -> str | None:
    media = content_type.split(";", 1)[0].strip().lower()
    if media.startswith("image/"):
        return media
    if media:
        return None
    return _mime_from_url(url)


def _mime_from_url(url: str) -> str:
    path = urlparse(url).path.lower()
    dot = path.rfind(".")
    suffix = path[dot:] if dot >= 0 else ""
    return _EXTENSION_MIME.get(suffix, "image/jpeg")


def _parse_period(period: object) -> dict:
    if not isinstance(period, dict):
        raise GeminiRequestError("Gemini 응답 형식이 아닙니다.")
    for field in ("label", "start", "end"):
        if field not in period:
            raise GeminiRequestError("필수 필드가 없습니다.")
    if not isinstance(period["label"], str):
        raise GeminiRequestError("필수 필드가 없습니다.")
    for field in ("start", "end"):
        if period[field] is not None and not isinstance(period[field], str):
            raise GeminiRequestError("필수 필드가 없습니다.")
    return {"label": period["label"], "start": period["start"], "end": period["end"]}


def _parse_item(item: object) -> dict:
    if not isinstance(item, dict):
        raise GeminiRequestError("Gemini 응답 형식이 아닙니다.")
    for field in ("name", "per", "reward"):
        if field not in item:
            raise GeminiRequestError("필수 필드가 없습니다.")
        if not isinstance(item[field], str):
            raise GeminiRequestError("필수 필드가 없습니다.")
    return {"name": item["name"], "per": item["per"], "reward": item["reward"]}

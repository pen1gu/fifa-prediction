import json
import os

import httpx

from app.db import load_env_file

DEFAULT_MODEL = "gemini-3.5-flash"
_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_TIMEOUT = 90.0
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
                },
                "required": list(_EVENT_FIELDS),
            },
        }
    },
    "required": ["events"],
}


class GeminiError(Exception):
    pass


class GeminiConfigError(GeminiError):
    pass


class GeminiRequestError(GeminiError):
    pass


def classify_events(prompt: str) -> list[dict]:
    load_env_file()
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiConfigError("GEMINI_API_KEY가 없습니다.")
    model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": _RESPONSE_SCHEMA,
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            response = client.post(
                _ENDPOINT.format(model=model),
                headers={"x-goog-api-key": api_key},
                json=body,
            )
            response.raise_for_status()
            payload = response.json()
    except GeminiRequestError:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise GeminiRequestError("Gemini 응답을 받지 못했습니다.") from exc
    return parse_events(payload)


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
    return [_parse_event(event) for event in events]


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


def _parse_event(event: object) -> dict:
    if not isinstance(event, dict):
        raise GeminiRequestError("Gemini 이벤트 형식이 아닙니다.")
    missing = [field for field in _EVENT_FIELDS if field not in event]
    if missing:
        raise GeminiRequestError("필수 필드가 없습니다.")
    for field in _STRING_FIELDS:
        if not isinstance(event[field], str):
            raise GeminiRequestError("필수 필드가 없습니다.")
    for field in _TIME_FIELDS:
        if event[field] is not None and not isinstance(event[field], str):
            raise GeminiRequestError("필수 필드가 없습니다.")
    if not isinstance(event["is_ad"], bool):
        raise GeminiRequestError("필수 필드가 없습니다.")
    return {field: event[field] for field in _EVENT_FIELDS}

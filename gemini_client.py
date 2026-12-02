"""Gemini Developer API SDK 경계. 자격 증명이나 원본 오류를 출력하지 않는다."""
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
DEFAULT_MODEL = "gemini-3.1-flash-lite"
TIMEOUT_MS = 60_000


class GeminiError(Exception):
    def __init__(self, message, *, category="unknown", invalid_key=False):
        super().__init__(message)
        self.category = category
        self.invalid_key = invalid_key


def configured_model():
    return os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


def configured_key():
    return os.getenv("GEMINI_API_KEY", "").strip()


def _client(key):
    if not key or len(key) > 512 or any(c.isspace() for c in key):
        raise GeminiError("Gemini API 키를 설정해 주세요.", category="authentication", invalid_key=True)
    return genai.Client(api_key=key, vertexai=False, http_options=types.HttpOptions(
        timeout=TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=1)))


def _convert_error(exc):
    if isinstance(exc, GeminiError):
        return exc
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return GeminiError("Gemini 응답 시간이 초과되었습니다. 잠시 후 다시 시도해 주세요.", category="network")
    if isinstance(exc, (httpx.TransportError, ConnectionError)):
        return GeminiError("Gemini에 연결하지 못했습니다. 네트워크 상태를 확인해 주세요.", category="network")
    if isinstance(exc, errors.APIError):
        code = exc.code
        if code in (401, 403) or (code == 400 and "API_KEY_INVALID" in str(getattr(exc, "details", ""))):
            return GeminiError("API 키 또는 모델 접근 권한을 확인해 주세요.", category="authentication", invalid_key=True)
        if code == 429:
            return GeminiError("Gemini 요청 한도에 도달했습니다. 잠시 후 다시 시도하거나 Google AI Studio에서 할당량을 확인해 주세요.", category="quota")
        if code in (400, 404):
            return GeminiError("Gemini 모델 또는 요청을 확인해 주세요. 모델의 계정 지원 여부도 확인해 주세요.", category="model")
        return GeminiError("Gemini 서비스가 요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.", category="service")
    return GeminiError("Gemini 요청을 처리하지 못했습니다. 설정을 확인한 뒤 다시 시도해 주세요.", category="unknown")


def validate_key(key, model=None):
    try:
        with _client(key) as client:
            details = client.models.get(model=model or configured_model())
            if "generateContent" not in (details.supported_actions or []):
                raise GeminiError("선택한 모델의 텍스트 생성 지원을 확인할 수 없습니다.", category="model")
    except Exception as exc:
        raise _convert_error(exc) from None


def stream_response(key, model, contents, system_instruction):
    try:
        with _client(key) as client:
            for chunk in client.models.generate_content_stream(
                model=model, contents=contents,
                config=types.GenerateContentConfig(system_instruction=system_instruction),
            ):
                for candidate in chunk.candidates or []:
                    if candidate.content:
                        for part in candidate.content.parts or []:
                            if part.text and not part.thought:
                                yield part.text
    except Exception as exc:
        raise _convert_error(exc) from None

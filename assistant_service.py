"""대화 문맥과 비서 지침을 구성한다."""
from gemini_client import GeminiError, configured_model, stream_response

SYSTEM_INSTRUCTION = (
    "당신은 사용자를 돕는 개인 비서입니다. 한국어로 명확하고 간결하게 답하고, "
    "확실하지 않은 사실은 불확실하다고 말하세요. 개인정보, 비밀번호 또는 API 키를 요청하지 마세요."
)
MAX_TURNS = 5


def build_contents(history, prompt):
    # Stored history contains complete user/model pairs only.
    messages = history[-(MAX_TURNS * 2):] + [{"role": "user", "content": prompt}]
    return [{"role": msg["role"], "parts": [{"text": msg["content"]}]} for msg in messages]


def answer_stream(key, history, prompt):
    emitted = False
    for text in stream_response(key, configured_model(), build_contents(history, prompt), SYSTEM_INSTRUCTION):
        emitted = True
        yield text
    if not emitted:
        raise GeminiError("답변을 생성하지 못했습니다. 질문을 바꿔 다시 시도해 주세요.", category="model")

"""API 키 설정과 세션별 스트리밍 대화 화면."""
import streamlit as st

from assistant_service import answer_stream
from gemini_client import GeminiError, configured_key, configured_model, validate_key


def current_key():
    return st.session_state.get("gemini_api_key") or ("" if st.session_state.get("gemini_env_disabled") else configured_key())


def render_key_settings():
    key = current_key()
    active = bool(key and st.session_state.get("gemini_key_verified"))
    status = "연결됨 · 키 확인" if active else "연결 안 됨 · API 키 설정"
    with st.container(key="gemini-key-active" if active else "gemini-key-inactive"):
        st.markdown("""<style>
        .st-key-gemini-key-active [data-testid="stPopoverButton"] {background-color:#167348;color:white;border-color:#167348;}
        .st-key-gemini-key-inactive [data-testid="stPopoverButton"] {background-color:#b42318;color:white;border-color:#b42318;}
        </style>""", unsafe_allow_html=True)
        with st.popover(("🟢 " if active else "🔴 ") + status, use_container_width=True):
            if key and not active:
                st.caption("API 키가 설정되어 있습니다. 키 확인 또는 첫 답변 성공 후 연결 상태가 표시됩니다.")
            st.caption("키 확인은 모델 정보만 조회하며, 실제 생성 권한이나 남은 할당량은 보장하지 않습니다.")
            with st.form("gemini_key_form", clear_on_submit=True):
                candidate = st.text_input("Gemini API 키", type="password", max_chars=512, help="환경변수 키를 확인할 때는 비워두세요.")
                submit = st.form_submit_button("키 확인 및 연결", use_container_width=True)
            if submit:
                proposed = candidate.strip() or key
                try:
                    with st.spinner("키를 확인하고 있습니다..."):
                        validate_key(proposed)
                except GeminiError as exc:
                    st.error(str(exc))
                else:
                    if candidate.strip():
                        st.session_state.gemini_api_key = proposed
                    st.session_state.gemini_env_disabled = False
                    st.session_state.gemini_key_verified = True
                    st.rerun()
            if key and st.button("키 연결 해제", use_container_width=True):
                st.session_state.pop("gemini_api_key", None)
                st.session_state.pop("chat_messages", None)
                st.session_state.gemini_env_disabled = True
                st.session_state.gemini_key_verified = False
                st.rerun()
            st.link_button("Google AI Studio에서 키 발급", "https://aistudio.google.com/app/apikey")


def render_chat():
    st.header("비서와 대화")
    st.caption(f"모델: {configured_model()} · 사용 등급과 과금 여부는 Google 프로젝트 설정에 따릅니다.")
    st.caption("대화는 Google에 전송됩니다. 무료 티어 데이터는 Google 제품 개선에 사용될 수 있으므로 개인정보, 비밀번호, 계정 정보와 API 키를 입력하지 마세요.")
    messages = st.session_state.setdefault("chat_messages", [])
    key = current_key()
    if not key:
        st.warning("Gemini API 키가 없습니다. 환경변수 또는 왼쪽 API 키 설정에서 입력해 주세요.")
    conversation = st.container(height=450, border=True)
    with conversation:
        if not messages:
            st.info("아래 입력창에 질문을 작성해 주세요.")
        for message in messages:
            with st.chat_message("assistant" if message["role"] == "model" else "user"):
                st.markdown(message["content"])
    if st.button("대화 내용 지우기", disabled=not messages):
        st.session_state.chat_messages = []
        st.rerun()
    prompt = st.chat_input("비서에게 질문하세요", disabled=not key or st.session_state.get("chat_inflight", False), max_chars=4000)
    if prompt and not st.session_state.get("chat_inflight", False):
        with conversation:
            st.session_state.chat_inflight = True
            try:
                with st.chat_message("user"):
                    st.markdown(prompt)
                with st.chat_message("assistant"):
                    reply = st.write_stream(answer_stream(key, messages, prompt))
                st.session_state.chat_messages = messages + [{"role": "user", "content": prompt}, {"role": "model", "content": reply}]
                st.session_state.gemini_key_verified = True
                st.rerun()
            except GeminiError as exc:
                if exc.invalid_key:
                    st.session_state.gemini_key_verified = False
                st.error(str(exc))
                st.info("응답이 중단되었습니다. 기존 대화는 유지되며 질문은 다시 입력해야 합니다.")
            finally:
                st.session_state.chat_inflight = False

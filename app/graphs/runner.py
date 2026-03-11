from __future__ import annotations

import logging

from app.graphs.errors import build_error_state
from app.graphs.nodes import cleanup_temp_files
from app.graphs.state import VoiceWorkflowState

logger = logging.getLogger(__name__)

_voice_process_graph = None
_text_translate_graph = None


# graph 객체를 첫 실행 시점에만 생성해 import 비용과 환경 의존을 늦춘다.
def _get_voice_process_graph():
    global _voice_process_graph
    if _voice_process_graph is None:
        from app.graphs.voice_process_graph import build_voice_process_graph

        _voice_process_graph = build_voice_process_graph()
    return _voice_process_graph


# text/translate graph 객체를 첫 실행 시점에만 생성한다.
def _get_text_translate_graph():
    global _text_translate_graph
    if _text_translate_graph is None:
        from app.graphs.text_translate_graph import build_text_translate_graph

        _text_translate_graph = build_text_translate_graph()
    return _text_translate_graph


# /process workflow 실행, 실패 상태 변환, 후처리 cleanup을 한 곳에서 감싼다.
def run_voice_process_workflow(initial_state: VoiceWorkflowState) -> VoiceWorkflowState:
    state = dict(initial_state)
    try:
        result = _get_voice_process_graph().invoke(state)
        return result
    except Exception as exc:
        logger.exception(
            "Voice process graph failed: user_id=%s, request_id=%s",
            state.get("user_id"),
            state.get("request_id"),
        )
        return build_error_state(state, exc)
    finally:
        try:
            cleanup_temp_files(state)
        except Exception:
            logger.warning("Temporary file cleanup failed after graph execution", exc_info=True)


# /text/translate workflow 실행과 실패 상태 변환을 공통 runner로 감싼다.
def run_text_translate_workflow(initial_state: VoiceWorkflowState) -> VoiceWorkflowState:
    state = dict(initial_state)
    try:
        return _get_text_translate_graph().invoke(state)
    except Exception as exc:
        logger.exception(
            "Text translate graph failed: user_id=%s, request_id=%s",
            state.get("user_id"),
            state.get("request_id"),
        )
        return build_error_state(state, exc)

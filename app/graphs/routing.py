from app.graphs.state import VoiceWorkflowState


# 입력 오디오가 변환 대상인지에 따라 다음 노드를 고른다.
def route_after_audio_detection(state: VoiceWorkflowState) -> str:
    return "convert_audio_if_needed" if state.get("should_convert_audio") else "transcribe_audio"


# /process 번역 결과에서 역번역 사용 여부에 따라 다음 단계를 고른다.
def route_after_process_translation(state: VoiceWorkflowState) -> str:
    return "back_translate_text" if state.get("should_back_translate", True) else "resolve_voice_id"


# /text/translate 번역 결과에서 역번역 사용 여부에 따라 다음 단계를 고른다.
def route_after_text_translation(state: VoiceWorkflowState) -> str:
    return "back_translate_text" if state.get("should_back_translate", True) else "synthesize_speech"


# 품질 평가 결과가 낮으면 번역을 한 번 더 시도하고, 아니면 다음 단계로 진행한다.
def route_after_quality_evaluation(state: VoiceWorkflowState) -> str:
    return "translate_text" if state.get("should_retry_translation") else "continue"


# 저장된 voice_id가 없으면 cloning 단계로 보낸다.
def route_after_voice_lookup(state: VoiceWorkflowState) -> str:
    return "clone_voice" if state.get("needs_voice_clone") else "synthesize_speech"


# stale voice 감지 시 voice를 재생성하고 아니면 응답 정리로 이동한다.
def route_after_tts(state: VoiceWorkflowState) -> str:
    if not state.get("stale_voice_detected"):
        return "finalize_response_metadata"
    return "recreate_voice" if state.get("should_recreate_stale_voice") else "clear_stale_voice"

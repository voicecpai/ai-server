from app.graphs.state import VoiceWorkflowState


def route_after_audio_detection(state: VoiceWorkflowState) -> str:
    return "convert_audio_if_needed" if state.get("should_convert_audio") else "transcribe_audio"


def route_after_translation(state: VoiceWorkflowState) -> str:
    return "back_translate_text" if state.get("should_back_translate", True) else "resolve_voice_id"


def route_after_voice_lookup(state: VoiceWorkflowState) -> str:
    return "clone_voice" if state.get("needs_voice_clone") else "synthesize_speech"


def route_after_tts(state: VoiceWorkflowState) -> str:
    return "recreate_voice" if state.get("stale_voice_detected") else "finalize_response_metadata"

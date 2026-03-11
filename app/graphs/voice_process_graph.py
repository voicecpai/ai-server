from langgraph.graph import END, START, StateGraph

from app.graphs.nodes import (
    back_translate_text,
    cleanup_temp_files,
    clone_voice,
    convert_audio_if_needed,
    detect_audio_format,
    finalize_response_metadata,
    initialize_process_request,
    recreate_voice,
    resolve_voice_id,
    synthesize_speech,
    transcribe_audio,
    translate_text,
)
from app.graphs.routing import (
    route_after_audio_detection,
    route_after_translation,
    route_after_tts,
    route_after_voice_lookup,
)
from app.graphs.state import VoiceWorkflowState


# /process 요청의 상태 전이와 복구 경로를 LangGraph로 조립한다.
def build_voice_process_graph():
    graph = StateGraph(VoiceWorkflowState)

    graph.add_node("initialize_process_request", initialize_process_request)
    graph.add_node("detect_audio_format", detect_audio_format)
    graph.add_node("convert_audio_if_needed", convert_audio_if_needed)
    graph.add_node("transcribe_audio", transcribe_audio)
    graph.add_node("translate_text", translate_text)
    graph.add_node("back_translate_text", back_translate_text)
    graph.add_node("resolve_voice_id", resolve_voice_id)
    graph.add_node("clone_voice", clone_voice)
    graph.add_node("synthesize_speech", synthesize_speech)
    graph.add_node("recreate_voice", recreate_voice)
    graph.add_node("finalize_response_metadata", finalize_response_metadata)
    graph.add_node("cleanup_temp_files", cleanup_temp_files)

    graph.add_edge(START, "initialize_process_request")
    graph.add_edge("initialize_process_request", "detect_audio_format")
    graph.add_conditional_edges(
        "detect_audio_format",
        route_after_audio_detection,
        {
            "convert_audio_if_needed": "convert_audio_if_needed",
            "transcribe_audio": "transcribe_audio",
        },
    )
    graph.add_edge("convert_audio_if_needed", "transcribe_audio")
    graph.add_edge("transcribe_audio", "translate_text")
    graph.add_conditional_edges(
        "translate_text",
        route_after_translation,
        {
            "back_translate_text": "back_translate_text",
            "resolve_voice_id": "resolve_voice_id",
        },
    )
    graph.add_edge("back_translate_text", "resolve_voice_id")
    graph.add_conditional_edges(
        "resolve_voice_id",
        route_after_voice_lookup,
        {
            "clone_voice": "clone_voice",
            "synthesize_speech": "synthesize_speech",
        },
    )
    graph.add_edge("clone_voice", "synthesize_speech")
    graph.add_conditional_edges(
        "synthesize_speech",
        route_after_tts,
        {
            "recreate_voice": "recreate_voice",
            "finalize_response_metadata": "finalize_response_metadata",
        },
    )
    graph.add_edge("recreate_voice", "synthesize_speech")
    graph.add_edge("finalize_response_metadata", "cleanup_temp_files")
    graph.add_edge("cleanup_temp_files", END)

    return graph.compile()

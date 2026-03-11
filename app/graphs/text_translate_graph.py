from langgraph.graph import END, START, StateGraph

from app.graphs.nodes import (
    back_translate_text,
    clear_stale_voice,
    finalize_response_metadata,
    initialize_text_translate_request,
    require_existing_voice_id,
    synthesize_speech,
    translate_text,
)
from app.graphs.routing import route_after_tts, route_after_translation
from app.graphs.state import VoiceWorkflowState


# /text/translate 요청의 번역과 TTS 흐름을 LangGraph로 조립한다.
def build_text_translate_graph():
    graph = StateGraph(VoiceWorkflowState)

    graph.add_node("initialize_text_translate_request", initialize_text_translate_request)
    graph.add_node("require_existing_voice_id", require_existing_voice_id)
    graph.add_node("translate_text", translate_text)
    graph.add_node("back_translate_text", back_translate_text)
    graph.add_node("synthesize_speech", synthesize_speech)
    graph.add_node("clear_stale_voice", clear_stale_voice)
    graph.add_node("finalize_response_metadata", finalize_response_metadata)

    graph.add_edge(START, "initialize_text_translate_request")
    graph.add_edge("initialize_text_translate_request", "require_existing_voice_id")
    graph.add_edge("require_existing_voice_id", "translate_text")
    graph.add_conditional_edges(
        "translate_text",
        route_after_translation,
        {
            "back_translate_text": "back_translate_text",
            "resolve_voice_id": "require_existing_voice_id",
        },
    )
    graph.add_edge("back_translate_text", "synthesize_speech")
    graph.add_conditional_edges(
        "synthesize_speech",
        route_after_tts,
        {
            "clear_stale_voice": "clear_stale_voice",
            "finalize_response_metadata": "finalize_response_metadata",
        },
    )
    graph.add_edge("clear_stale_voice", END)
    graph.add_edge("finalize_response_metadata", END)

    return graph.compile()

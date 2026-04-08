from langgraph.graph import END, START, StateGraph

from app.graphs.nodes import (
    back_translate_text,
    clear_stale_voice,
    evaluate_translation_quality,
    finalize_response_metadata,
    initialize_text_translate_request,
    require_existing_voice_id,
    synthesize_speech,
    translate_text,
)
from app.graphs.routing import route_after_quality_evaluation, route_after_text_translation, route_after_tts
from app.graphs.state import VoiceWorkflowState


# /text/translate 요청의 번역과 TTS 흐름을 LangGraph로 조립한다.
def build_text_translate_graph():
    graph = StateGraph(VoiceWorkflowState)

    graph.add_node("initialize_text_translate_request", initialize_text_translate_request) # 요청 기본 상태 초기화 
    graph.add_node("require_existing_voice_id", require_existing_voice_id) # /text/translate은 기존 목소리 ID가 반드시 필요하므로, 요청에서 목소리 ID 추출 및 유효성 검증
    graph.add_node("translate_text", translate_text) # 입력 텍스트 번역 
    graph.add_node("back_translate_text", back_translate_text) # 번역된 텍스트를 원어로 역번역하여 품질 검증
    graph.add_node("evaluate_translation_quality", evaluate_translation_quality) # 원문과 역번역을 비교해 품질 점수를 계산하고 재번역 여부를 결정
    graph.add_node("synthesize_speech", synthesize_speech) # 번역된 텍스트로 음성 합성
    graph.add_node("clear_stale_voice", clear_stale_voice) # /text/translate 요청은 기존 목소리를 재사용하므로, 합성 후 원본과 품질
    graph.add_node("finalize_response_metadata", finalize_response_metadata) # 응답에 필요한 메타데이터 최종 정리

    graph.add_edge(START, "initialize_text_translate_request") # /text/translate 요청이 들어오면 상태 초기화부터 시작
    graph.add_edge("initialize_text_translate_request", "require_existing_voice_id") # 상태 초기화 후 기존 목소리 ID 요구로 이동
    graph.add_edge("require_existing_voice_id", "translate_text") # 기존 목소리 ID가 유효하면 텍스트 번역으로 이동
    graph.add_conditional_edges( # 번역 결과에 따라 역번역 필요 여부 결정
        "translate_text",
        route_after_text_translation,
        {
            "back_translate_text": "back_translate_text",
            "synthesize_speech": "synthesize_speech",
        },
    )
    graph.add_edge("back_translate_text", "evaluate_translation_quality") # 역번역이 있으면 평가 단계를 거쳐 품질을 확인한다.
    graph.add_conditional_edges(
        "evaluate_translation_quality",
        route_after_quality_evaluation,
        {
            "translate_text": "translate_text",
            "continue": "synthesize_speech",
        },
    )
    graph.add_conditional_edges( # 합성된 음성 품질에 따라 재생성 필요 여부 결정
        "synthesize_speech",
        route_after_tts,
        {
            "clear_stale_voice": "clear_stale_voice",
            "finalize_response_metadata": "finalize_response_metadata",
        },
    )
    graph.add_edge("clear_stale_voice", END) # /text/translate은 기존 목소리를 재사용하므로, 품질이 낮거나 원본과 달라서 재생성이 필요한 경우에도 기존 목소리를 유지하고 응답 메타데이터 정리로 이동
    graph.add_edge("finalize_response_metadata", END) # 응답 메타데이터 정리 후 종료

    return graph.compile()

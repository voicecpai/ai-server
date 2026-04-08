from langgraph.graph import END, START, StateGraph

from app.graphs.nodes import (
    back_translate_text,
    cleanup_temp_files,
    clone_voice,
    convert_audio_if_needed,
    detect_audio_format,
    evaluate_translation_quality,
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
    route_after_process_translation,
    route_after_quality_evaluation,
    route_after_tts,
    route_after_voice_lookup,
)
from app.graphs.state import VoiceWorkflowState


# /process 요청의 상태 전이와 복구 경로를 LangGraph로 조립한다.
def build_voice_process_graph():
    graph = StateGraph(VoiceWorkflowState)

    # /process는 입력 음성이 있으므로 STT, 번역, voice 복구까지 포함한 전체 파이프라인을 가진다.
    graph.add_node("initialize_process_request", initialize_process_request) # 요청 기본 상태 초기화
    graph.add_node("detect_audio_format", detect_audio_format) # 오디오 포맷 감지 및 변환 필요 여부 결정
    graph.add_node("convert_audio_if_needed", convert_audio_if_needed) # 필요시 오디오 변환
    graph.add_node("transcribe_audio", transcribe_audio) # 오디오에서 텍스트 추출
    graph.add_node("translate_text", translate_text) # 추출된 텍스트 번역
    graph.add_node("back_translate_text", back_translate_text)  # 번역된 텍스트를 원어로 역번역하여 품질 검증
    graph.add_node("evaluate_translation_quality", evaluate_translation_quality) # 원문과 역번역을 비교해 품질 점수를 계산하고 재번역 여부를 결정
    graph.add_node("resolve_voice_id", resolve_voice_id) # 음성 클론에 사용할 목소리 ID 결정
    graph.add_node("clone_voice", clone_voice) # 목소리 클론이 필요한 경우 클론 생성
    graph.add_node("synthesize_speech", synthesize_speech)  # 번역된 텍스트로 음성 합성
    graph.add_node("recreate_voice", recreate_voice) # 합성된 음성 품질이 낮거나 원본과 달라서 재생성이 필요한 경우 목소리 재생성
    graph.add_node("finalize_response_metadata", finalize_response_metadata) # 응답에 필요한 메타데이터 최종 정리
    graph.add_node("cleanup_temp_files", cleanup_temp_files) # 임시 파일 정리

    graph.add_edge(START, "initialize_process_request") # /process 요청이 들어오면 상태 초기화부터 시작
    graph.add_edge("initialize_process_request", "detect_audio_format") # 상태 초기화 후 오디오 포맷 감지로 이동

    # webm은 STT 전에 wav 변환이 필요할 수 있고, 이미 처리 가능한 포맷이면 바로 STT로 보낸다.
    graph.add_conditional_edges( # 오디오 포맷 감지 결과에 따라 변환 필요 여부 결정
        "detect_audio_format",
        route_after_audio_detection,
        {
            "convert_audio_if_needed": "convert_audio_if_needed",
            "transcribe_audio": "transcribe_audio",
        },
    )
    graph.add_edge("convert_audio_if_needed", "transcribe_audio") # 변환이 끝나면 공통적으로 STT 단계로 합류한다.
    graph.add_edge("transcribe_audio", "translate_text") # 감지된 원문 텍스트를 기준으로 번역 단계로 이동한다.

    # 역번역은 품질 확인과 비교용 부가 단계이므로 옵션에 따라 건너뛸 수 있다.
    graph.add_conditional_edges(
        "translate_text",
        route_after_process_translation,
        {
            "back_translate_text": "back_translate_text",
            "resolve_voice_id": "resolve_voice_id",
        },
    )
    graph.add_edge("back_translate_text", "evaluate_translation_quality") # 역번역이 있으면 품질 평가를 거쳐 재번역 여부를 판단한다.
    graph.add_conditional_edges(
        "evaluate_translation_quality",
        route_after_quality_evaluation,
        {
            "translate_text": "translate_text",
            "continue": "resolve_voice_id",
        },
    )

    # 사용자별 저장 voice_id가 있으면 재사용하고, 없으면 입력 음성으로 새 voice를 만든다.
    graph.add_conditional_edges(
        "resolve_voice_id",
        route_after_voice_lookup,
        {
            "clone_voice": "clone_voice",
            "synthesize_speech": "synthesize_speech",
        },
    )
    graph.add_edge("clone_voice", "synthesize_speech") # 신규 voice 생성 후 동일한 TTS 단계로 합류한다.

    # /process는 입력 음성이 있으므로 stale voice를 감지하면 recreate 후 재시도할 수 있다.
    graph.add_conditional_edges(
        "synthesize_speech",
        route_after_tts,
        {
            "recreate_voice": "recreate_voice",
            "finalize_response_metadata": "finalize_response_metadata",
        },
    )
    graph.add_edge("recreate_voice", "synthesize_speech") # 복구 가능한 경우 voice를 다시 만든 뒤 TTS를 한 번 더 시도한다.
    graph.add_edge("finalize_response_metadata", "cleanup_temp_files") # 응답 계약을 완성한 뒤 임시 파일을 정리한다.
    graph.add_edge("cleanup_temp_files", END) # graph 종료 전 마지막 정리 단계

    return graph.compile()

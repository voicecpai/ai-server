from __future__ import annotations

from typing import Any, Literal, TypedDict


class VoiceWorkflowState(TypedDict, total=False):
    # 요청 단위를 식별하는 workflow 실행 ID
    request_id: str
    # 어떤 endpoint 흐름에서 생성된 상태인지 구분
    # 3가지 기능이 있습니다. 실시간 음성 변환/생성, 텍스트 번역, 텍스트 번역 + 역번역
    route: Literal["process", "text", "text_translate"]
    # voice 조회/생성 및 결과 접근 제어에 사용하는 사용자 ID
    user_id: str

    # /text, /text/translate 계열에서 입력으로 받은 원본 텍스트
    input_text: str
    # 최종 번역 대상 언어
    target_lang: str
    # 번역 정책을 바꿀 수 있는 선택적 도메인 정보
    domain: str | None
    # 번역 시 참고하는 도메인 항목 목록
    glossary_terms: list[dict[str, Any]]

    # 업로드된 원본 파일명
    original_filename: str
    # 업로드 파일 확장자
    original_ext: str
    # 업로드 직후 저장한 임시 파일 경로
    temp_path: str
    # 변환된 WAV 파일 경로
    wav_path: str | None
    # STT/voice cloning에 실제로 사용할 음성 샘플 경로
    voice_sample_path: str | None

    # STT 또는 입력 텍스트로 확정된 원문 텍스트
    source_text: str
    # STT가 감지한 원문 언어 코드
    detected_source_language: str | None
    # target_lang으로 번역된 결과 텍스트
    translated_text: str
    # 번역 품질 확인용 역번역 텍스트
    back_translated_text: str
    # 원문과 역번역 비교 기반 번역 품질 점수
    translation_quality_score: float
    # 번역 품질 등급
    translation_quality_level: Literal["high", "medium", "low"] | None
    # 번역 품질 판단 사유
    translation_quality_reason: str | None
    # 번역 품질 통과 여부
    translation_quality_passed: bool
    # 평가 결과에 따라 재번역이 필요한지 여부
    should_retry_translation: bool
    # 저품질 번역으로 인해 재시도한 횟수
    translation_retry_count: int

    # 사용자에게 연결된 ElevenLabs voice 식별자
    voice_id: str | None
    # voice_id가 캐시/신규 생성/재생성 중 어디서 왔는지 표시
    voice_id_source: Literal["cache", "cloned", "recreated"] | None
    # endpoint 응답 생성 시 붙일 헤더 값
    response_headers: dict[str, str]

    # 최종 TTS 결과 오디오 바이트 스트리밍
    audio_bytes: bytes

    # 입력 오디오를 변환해야 하는지 여부
    should_convert_audio: bool
    # 역번역 단계를 수행할지 여부
    should_back_translate: bool
    # 저장된 voice가 없어 신규 clone이 필요한지 여부
    needs_voice_clone: bool
    # TTS 과정에서 stale voice가 감지되었는지 여부
    stale_voice_detected: bool
    # stale voice를 자동 재생성해서 복구할지 여부
    should_recreate_stale_voice: bool

    # 현재 workflow의 실행 상태
    status: Literal["running", "completed", "failed"]
    # 실패 시 클라이언트/endpoint가 해석할 수 있는 에러 코드
    error_code: str | None
    # 실패 원인을 설명하는 메시지
    error_message: str | None
    # 단계별 디버깅/추적용 로그 메시지
    logs: list[str]
    # 처리 시간, 호출 횟수 등 관측성 메타데이터
    metrics: dict[str, Any]

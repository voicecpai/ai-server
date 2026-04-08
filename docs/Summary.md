# Voice Translation Server 문서 요약

이 파일은 주요 문서들의 핵심만 빠르게 파악하기 위한 요약본이다.

문서 읽는 순서:

`../README.md` -> `./Detail.md` -> `./Diagram.md` -> `./State.md` -> `./Langgraph.md`

## 1. README.md 요약

- 이 프로젝트는 FastAPI 기반 음성 처리 서버로, 업로드한 음성을 STT로 텍스트화하고 번역한 뒤 사용자 목소리로 다시 TTS를 생성한다.
- 핵심 기능은 음성 업로드, Whisper 기반 STT, OpenAI 번역, ElevenLabs 음성 클로닝/TTS, JWT 인증이다.
- 주요 API는 `/health`, `/api/v1/voice/process`, `/api/v1/voice/text`이며, `/process`는 업로드 음성 기반 전체 파이프라인을 수행한다.
- 처리 결과는 `requestId`, `voiceId`, 원문/번역/역번역 텍스트, 생성 오디오 URL 형태로 반환된다.
- 저장소 구조, 환경 변수, 실행 방법, 업로드 파일 및 SQLite voice 매핑 저장 방식까지 프로젝트 운영에 필요한 기본 정보를 제공한다.

## 2. Detail.md 요약

- 이 문서는 프로젝트를 "멀티스텝 AI 워크플로 서버"로 설명하며, 단순 endpoint 중심 구현이 왜 한계에 부딪히는지부터 정리한다.
- 기존에는 endpoint 내부에 파일 저장, STT, 번역, voice 조회/생성, TTS, 복구, 응답 생성이 섞여 있었고, 이를 LangGraph 기반 구조로 분리했다.
- 현재 구조의 핵심 흐름은 `endpoint -> runner -> graph -> node -> service -> external API`다.
- `State`는 단계 간 공유 계약, `Node`는 작업 단위, `Routing`은 분기 정책, `Runner`는 graph 실행 어댑터, `Service`는 외부 API 연동 계층으로 정의된다.
- `/process`와 `/text/translate`는 비슷해 보여도 stale `voice_id` 복구 정책이 달라 별도 workflow로 분리된다.
- 이 문서는 현재 구조가 full agent가 아니라 상태 기반 workflow이며, 이후 domain 정책, quality loop, checkpoint, `/text` graph 전환까지 확장 가능하다고 본다.

## 3. Diagram.md 요약

- 이 문서는 위 아키텍처를 Mermaid 다이어그램 중심으로 한눈에 설명하는 자료다.
- 전체 계층 구조, 주요 파일 의존 관계, `/process`와 `/text/translate`의 endpoint 흐름, LangGraph 내부 분기 구조를 시각적으로 정리한다.
- 핵심 메시지는 endpoint가 직접 비즈니스 로직을 수행하지 않고, graph 결과를 HTTP 응답으로 변환하는 얇은 transport layer라는 점이다.
- `/process`는 음성 입력이 있으므로 stale voice 발생 시 재생성 후 재시도할 수 있지만, `/text/translate`는 기존 voice가 반드시 필요하므로 stale 시 삭제 후 재등록을 유도한다.
- State, Node, Routing, Runner, Service가 각각 어떤 책임을 가지는지 시각화되어 있어 발표 자료나 온보딩 문서로 적합하다.
- 현재 구조는 deterministic workflow에서 시작하지만, 이후 policy-driven workflow와 제한된 agentic workflow로 확장 가능한 기반이라는 점을 강조한다.

## 4. State.md 요약

- `VoiceWorkflowState`는 단순 데이터 묶음이 아니라 입력, 중간 산출물, 분기 신호, 오류 상태, 최종 응답 재료를 공유하는 공통 계약이다.
- `TypedDict(total=False)`를 사용한 이유는 node가 상태 전체가 아니라 변경된 일부만 반환하는 partial update 방식이기 때문이다.
- 같은 State를 `/process`와 `/text/translate`가 공유하는 이유는 공통 산출물과 node 재사용성이 높고, endpoint 결과 처리까지 단순해지기 때문이다.
- 필드는 크게 요청 식별, 입력 의미, 파일 경로, 처리 결과, 분기/복구 제어, 종료 상태/관측성으로 나뉜다.
- 이 설계의 장점은 입력/결과/제어 신호 분리, canonical field 도입, stale voice의 상태 표현, transport와 workflow의 느슨한 결합이다.
- 한계로는 `request_fingerprint` 타입 누락, `logs`/`metrics` 활용 부족, route별 필수 필드 불명확성, `audio_bytes` 보관의 메모리 비용이 지적된다.

## 5. Langgraph.md 요약

- 이 문서는 현재 서버가 agent라기보다는 "조건 분기가 있는 순차 파이프라인"이며, 그래서 LangGraph가 적합한 orchestration 도구라고 판단한다.
- LangGraph 도입 목적은 LLM 자체를 더 똑똑하게 만드는 것이 아니라, 상태 전이, 분기, 재시도, 복구, 확장 포인트를 구조적으로 관리하는 데 있다.
- 권장 방식은 기존 `services` 계층은 유지하고, 그 위에 `graphs` 계층을 추가해 endpoint를 얇게 만드는 부분 도입 방식이다.
- 핵심 설계 원칙은 서비스 재사용, HTTP와 workflow 분리, 명시적 state 관리, 그리고 초기에는 deterministic workflow로 시작하는 것이다.
- 마이그레이션 순서는 state object 정리 -> `/process` graph 전환 -> `/text/translate` 전환 -> `/text` 전환 -> quality loop/fallback 확장 순으로 제안된다.
- 최종 결론은 이 프로젝트를 지금 당장 full autonomous agent로 볼 필요는 없지만, LangGraph로 구조화하기에 매우 적합한 멀티스텝 음성 통역 워크플로라는 것이다.

## 6. 전체 문서 한 줄 요약

이 프로젝트는 FastAPI가 HTTP 경계를 담당하고, LangGraph가 상태 기반 음성 번역 워크플로를 오케스트레이션하며, 서비스 계층이 OpenAI와 ElevenLabs 같은 외부 시스템을 실제로 호출하는 구조로 정리되어 있다.

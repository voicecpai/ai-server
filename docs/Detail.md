# Voice Translation Server 아키텍처 상세 설명

README.md -> docs/Detail.md -> docs/Diagram.md -> docs/State.md -> docs/Langgraph.md

## 1. 문서 목적

이 문서는 현재 `voicetwin-ai/ai-server` 프로젝트의 구조를, 특히 `LangGraph` 기반 오케스트레이션 관점에서 상세히 설명하기 위한 문서다.

이 문서는 단순히 "무슨 파일이 추가되었는지"를 적는 문서가 아니라, 다음 질문에 답하도록 작성한다.

1. 이 프로젝트는 어떤 문제를 해결하는 서버인가
2. 기존 구조의 한계는 무엇이었는가
3. 왜 `LangGraph`를 도입했는가
4. `LangChain`, `LangGraph`, `State`, `Node`, `Routing`, `Runner`, `Service`는 각각 어떤 역할을 하는가
5. 실제 요청 하나가 시스템 내부를 어떻게 흐르는가
6. 엔드포인트별 정책 차이는 어디에서 어떻게 표현되는가
7. 앞으로 이 구조가 어떤 방향으로 확장될 수 있는가

이 문서는 면접, 포트폴리오, 기술 회고, 협업 온보딩 문서로 재사용할 수 있도록 자세히 작성했다.

---

## 2. 프로젝트의 본질

이 프로젝트는 `사용자 음성을 기반으로 개인 voice를 만들고`, 그 voice를 사용해서 `다른 언어로 번역된 결과를 다시 사용자의 목소리로 들려주는 서버`다.

핵심 기능은 크게 네 가지다.

1. 음성 업로드 및 전처리
2. STT(Speech-to-Text)
3. 번역
4. TTS(Text-to-Speech) + 개인 voice 재사용 또는 생성

현재 주요 API는 다음과 같다.

- `POST /api/v1/voice/process`
- `POST /api/v1/voice/text`
- `POST /api/v1/voice/text/translate`

각 API의 의미는 다르다.

### `/process`

- 음성 파일을 업로드한다
- 음성을 텍스트로 바꾼다
- 텍스트를 목표 언어로 번역한다
- 필요하면 사용자의 voice를 생성한다
- 번역된 텍스트를 사용자 목소리로 합성한다

### `/text`

- 이미 등록된 사용자의 `voice_id`를 이용해
- 입력 텍스트를 바로 음성으로 합성한다

### `/text/translate`

- 이미 등록된 `voice_id`를 이용해
- 입력 텍스트를 다른 언어로 번역하고
- 번역된 텍스트를 사용자 목소리로 합성한다

즉, 이 프로젝트는 단순 TTS 서버가 아니라, `입력 형태`, `사용자 voice 상태`, `복구 전략`, `번역 여부`에 따라 여러 단계를 조합해야 하는 `멀티스텝 AI 워크플로 서버`다.

---

## 3. 기존 구조와 한계

초기 구현은 FastAPI endpoint 안에서 거의 모든 로직을 직접 수행하는 구조였다.

예를 들면 `/process` endpoint 안에서 다음이 한 번에 처리됐다.

1. 파일 저장
2. 오디오 변환
3. STT
4. 번역
5. 역번역
6. voice 조회
7. voice 생성
8. TTS
9. stale `voice_id` 복구
10. 응답 헤더 생성
11. 파일 cleanup

이 구조는 작은 프로젝트에서는 단순하고 빠르게 구현할 수 있다는 장점이 있다.

하지만 단계가 많아지면 문제가 생긴다.

- `try/except`가 endpoint 안에 겹겹이 쌓인다
- 비즈니스 로직과 HTTP 응답 로직이 섞인다
- 특정 단계의 실패를 "복구 가능한 상태"로 볼지 "즉시 실패"로 볼지 코드 구조상 불분명해진다
- 엔드포인트별 정책 차이를 if/else로 계속 누적하게 된다
- 테스트도 endpoint 단위로밖에 검증하기 어려워진다

이 문제는 단순히 "코드가 길어진다" 수준이 아니라, 나중에 아래 기능을 붙일 때 더 커진다.

- 언어 자동 감지
- 도메인별 정책
- glossary 강화
- 품질 평가 루프
- 모델 fallback
- 사람 승인 단계
- checkpointing / 재개

즉, 기존 구조는 "동작은 하지만, 점점 커질수록 오케스트레이션을 endpoint가 감당해야 하는 구조"였다.

---

## 4. 왜 LangGraph를 도입했는가

### 4.1 핵심 이유

이 프로젝트는 완전한 자유형 agent라기보다, `상태 기반 멀티스텝 워크플로`다.

그리고 `LangGraph`는 바로 이런 문제에 강하다.

LangGraph를 도입한 이유는 단순하다.

- 각 단계를 `Node`로 쪼개고
- 단계 간 데이터를 `State`로 명시적으로 전달하고
- 분기 기준을 `Routing`으로 분리하고
- 전체 흐름을 `Graph`로 선언적으로 표현하기 위해서다

즉, `LangGraph`는 이 프로젝트에서 "AI를 더 똑똑하게 하는 도구"라기보다,  
"AI와 비즈니스 단계들을 더 잘 조직하는 오케스트레이션 프레임워크"로 사용된다.

### 4.2 왜 그냥 함수 호출로 두지 않았는가

단순 함수 호출 체인도 가능하다. 하지만 그 방식은 다음에 취약하다.

- 분기 증가
- 정책 차이 증가
- 복구 전략 다양화
- 단계별 상태 기록
- 향후 loop나 fallback 추가

LangGraph는 이런 흐름을 `상태 전이`와 `노드 연결`로 명시적으로 보여준다.

즉, 이 프로젝트에서 LangGraph는 "코드를 예쁘게 만들기 위한 장식"이 아니라,  
`복잡해질 워크플로를 구조적으로 관리하기 위한 선택`이다.

---

## 5. LangChain과 LangGraph의 관계

이 문맥에서 `LangChain`과 `LangGraph`는 같은 것이 아니다.

### 5.1 LangChain

LangChain은 보통 아래처럼 `LLM 호출`, `prompt`, `parser`, `tool` 같은 컴포넌트를 조합하는 데 많이 쓰인다.

- prompt template
- output parser
- chain 구성
- tool abstraction
- retrieval 연동

즉, "한 단계의 AI 작업"이나 "LLM 중심 처리 흐름"을 쉽게 만들기 위한 라이브러리 색이 강하다.

### 5.2 LangGraph

LangGraph는 `상태를 가진 workflow orchestration`에 더 초점이 있다.

- 상태(State)
- 노드(Node)
- 분기(Routing)
- loop
- recovery
- checkpoint
- 장기 실행 흐름

즉, 이 프로젝트에서 필요한 것은 "LLM 프롬프트 구성"보다 "멀티스텝 처리 흐름 관리"이기 때문에 LangGraph가 더 적합하다.

### 5.3 이 프로젝트에서의 실제 관계

현재 이 프로젝트는 `LangChain 중심 앱`은 아니다.

대신 아래와 같이 이해하면 정확하다.

- OpenAI / ElevenLabs / audio processing 서비스가 실제 작업 수행
- LangGraph가 그 작업 순서와 분기를 관리
- 필요하다면 이후 LangChain 컴포넌트를 특정 node 내부에서 사용할 수 있음

즉, 이 프로젝트에서 LangGraph는 상위 orchestration 역할이고, LangChain은 나중에 필요하면 특정 node 안에서 쓸 수 있는 하위 도구다.

---

## 6. 현재 아키텍처 개요

현재 구조는 크게 네 층으로 나뉜다.

### 6.1 Transport Layer

- FastAPI endpoint
- JWT 인증
- 요청 파싱
- HTTP 응답 변환

대표 파일:

- `app/api/v1/endpoints/voice_translation.py`
- `app/core/security.py`
- `app/main.py`

### 6.2 Orchestration Layer

- workflow state 정의
- workflow node 정의
- graph 정의
- routing 분기
- runner
- workflow error 체계

대표 파일:

- `app/graphs/state.py`
- `app/graphs/nodes.py`
- `app/graphs/routing.py`
- `app/graphs/errors.py`
- `app/graphs/voice_process_graph.py`
- `app/graphs/text_translate_graph.py`
- `app/graphs/runner.py`

### 6.3 Service Layer

- 외부 API 호출
- 저장소 접근
- 음성 처리 세부 구현

대표 파일:

- `app/services/stt_service.py`
- `app/services/translation_service.py`
- `app/services/voice_service.py`
- `app/services/audio_service.py`
- `app/services/voice_store.py`

### 6.4 External Systems

- OpenAI
- ElevenLabs
- 업로드 파일 시스템
- SQLite voice mapping

즉, 현재 아키텍처는 `endpoint -> runner -> graph -> node -> service -> external API` 흐름으로 이해하면 된다.

---

## 7. State란 무엇인가

### 7.1 정의

`State`는 workflow의 각 단계가 공유하는 공통 데이터 집합이다.

이 프로젝트에서는 `VoiceWorkflowState`가 그 역할을 한다.

대표적인 state 필드는 다음과 같다.

- `request_id`
- `route`
- `user_id`
- `input_text`
- `target_lang`
- `domain`
- `glossary_terms`
- `temp_path`
- `voice_sample_path`
- `source_text`
- `detected_source_language`
- `translated_text`
- `back_translated_text`
- `voice_id`
- `audio_bytes`
- `should_back_translate`
- `stale_voice_detected`
- `should_recreate_stale_voice`
- `error_code`
- `error_message`
- `response_headers`

### 7.2 왜 중요한가

LangGraph에서 가장 중요한 것은 사실 node보다 state다.

이유는 간단하다.

- node는 state를 읽고
- 작업을 수행한 뒤
- state 일부를 업데이트하고
- 다음 node는 그 결과를 다시 읽는다

즉, state가 곧 workflow의 기억(memory) 역할을 한다.

### 7.3 이 프로젝트에서 state가 하는 일

이 프로젝트에서 state는 크게 네 역할을 한다.

#### 1. 입력 보관

- target language
- domain
- glossary
- input text
- temp file path

#### 2. 중간 결과 전달

- source text
- translated text
- detected source language
- back-translated text
- voice id

#### 3. 분기 제어

- `should_convert_audio`
- `should_back_translate`
- `needs_voice_clone`
- `stale_voice_detected`
- `should_recreate_stale_voice`

#### 4. 오류/응답 관리

- `status`
- `error_code`
- `error_message`
- `response_headers`

즉, state는 단순 저장소가 아니라 `워크플로를 제어하는 데이터 구조`다.

---

## 8. Node란 무엇인가

### 8.1 정의

`Node`는 workflow 안에서 한 가지 역할을 수행하는 단위 함수다.

이 프로젝트에서 node는 대부분 다음 형태를 가진다.

- state 일부를 읽는다
- service를 호출한다
- 결과를 state 업데이트 형태로 반환한다
- 실패 시 workflow error를 던진다

### 8.2 이 프로젝트의 주요 node

#### 초기화 관련

- `initialize_process_request`
- `initialize_text_translate_request`

#### 오디오 관련

- `detect_audio_format`
- `convert_audio_if_needed`
- `transcribe_audio`

#### 번역 관련

- `translate_text`
- `back_translate_text`

#### voice 관련

- `resolve_voice_id`
- `require_existing_voice_id`
- `clone_voice`
- `recreate_voice`
- `clear_stale_voice`

#### TTS 관련

- `synthesize_speech`

#### 응답/후처리 관련

- `finalize_response_metadata`
- `cleanup_temp_files`

### 8.3 Node 설계 원칙

이 프로젝트에서 node는 다음 원칙을 따른다.

1. 한 node는 한 가지 책임만 가진다
2. 외부 API 호출은 가급적 service layer를 재사용한다
3. node는 HTTP를 모른다
4. node는 상태를 기반으로 동작한다
5. node는 복구 가능한 실패를 workflow 관점에서 표현한다

즉, node는 "업무 단위 함수"이지, endpoint나 controller가 아니다.

---

## 9. Routing이란 무엇인가

### 9.1 정의

`Routing`은 "다음에 어떤 node로 갈지"를 결정하는 함수다.

이 프로젝트에서는 `routing.py`가 이 역할을 담당한다.

대표 함수:

- `route_after_audio_detection`
- `route_after_translation`
- `route_after_voice_lookup`
- `route_after_tts`

### 9.2 왜 별도 파일로 분리했는가

분기 로직을 graph 정의 안에 직접 섞으면 graph 파일이 커질수록 읽기 어려워진다.

그래서 다음처럼 역할을 나눴다.

- node: 실제 작업 수행
- routing: 다음 단계 결정
- graph: 전체 연결 구조 선언

이렇게 분리하면 가독성이 좋아지고, 정책 변경 시 수정 지점도 명확해진다.

### 9.3 이 프로젝트에서 routing이 중요한 이유

가장 대표적인 예가 stale `voice_id` 처리다.

`route_after_tts`는 다음을 결정한다.

- stale voice가 아니면 `finalize_response_metadata`
- stale voice이고 재생성 허용이면 `recreate_voice`
- stale voice이고 재생성 비허용이면 `clear_stale_voice`

즉, routing은 단순한 분기 함수가 아니라 `복구 정책을 코드 구조로 표현하는 지점`이다.

---

## 10. Runner란 무엇인가

### 10.1 정의

`Runner`는 graph 실행을 감싸는 실행 어댑터다.

현재 파일:

- `app/graphs/runner.py`

현재 제공 함수:

- `run_voice_process_workflow`
- `run_text_translate_workflow`

### 10.2 Runner가 하는 일

1. graph lazy loading
2. graph invoke 실행
3. 예외 발생 시 workflow error state 생성
4. 필요 시 cleanup 보조

### 10.3 왜 endpoint에서 graph를 직접 호출하지 않았는가

endpoint가 직접 `graph.invoke(...)` 하면 다시 graph 내부 예외, graph 초기화, cleanup을 알아야 한다.

runner를 두면 endpoint는 다음만 하면 된다.

- 초기 state 생성
- runner 호출
- 결과를 HTTP로 변환

즉, runner는 orchestration layer와 transport layer 사이의 `실행 경계 어댑터`다.

### 10.4 lazy loading을 한 이유

graph 객체를 import 시점에 바로 생성하지 않은 이유는 두 가지다.

1. 환경 의존을 늦추기 위해
2. 테스트 시 mocking을 쉽게 하기 위해

이건 작은 디테일처럼 보여도 중요하다. import 시점 비용과 의존성을 줄이면 테스트와 배포 안정성이 좋아진다.

---

## 11. Service Layer의 역할

LangGraph가 도입됐다고 해서 service layer가 사라진 것은 아니다.

오히려 service layer는 여전히 중요하다. 실제 외부 작업은 대부분 여기서 일어난다.

### `audio_service.py`

- WebM -> WAV 변환

### `stt_service.py`

- OpenAI STT 호출
- 현재는 전사 텍스트와 감지 언어를 함께 반환

### `translation_service.py`

- OpenAI 번역
- 원문 언어 기준 back translation
- glossary / domain prompt 반영

### `voice_service.py`

- voice mapping 조회
- ElevenLabs voice clone
- voice 재생성
- TTS stream 생성

### `voice_store.py`

- SQLite 기반 `user_id -> voice_id` 매핑 저장

즉, service layer는 "실제 도구 사용"을 담당하고, LangGraph는 "도구를 어떤 순서로 어떤 정책으로 사용할지"를 담당한다.

---

## 12. `/process` 워크플로 아키텍처

`/process`는 현재 가장 복잡한 workflow다.

### 12.1 개념적 흐름

1. 요청 초기화
2. 오디오 형식 확인
3. 필요 시 변환
4. STT
5. 번역
6. 감지된 원문 언어 기준 back translation
7. voice 조회
8. 없으면 voice clone
9. TTS
10. stale voice면 재생성
11. 응답 메타데이터 구성
12. cleanup

### 12.2 graph 수준 표현

이 흐름은 `voice_process_graph.py`에서 `StateGraph`로 조립된다.

즉, `/process`는 이제 endpoint 안에서 긴 절차형 코드로 실행되는 것이 아니라, graph가 선언한 순서대로 실행된다.

### 12.3 왜 중요한가

`/process`는 복구 가능한 경로가 존재한다.

예:

- voice가 없으면 clone
- stale voice면 recreate

이런 흐름은 endpoint의 중첩된 `try/except`보다 graph 기반이 훨씬 잘 표현한다.

---

## 13. `/text/translate` 워크플로 아키텍처

`/text/translate`는 `/process`와 비슷하지만 중요한 차이가 있다.

### 13.1 공통점

- 번역
- back translation
- TTS
- 응답 헤더 구성

### 13.2 차이점

- 파일 입력이 없다
- 음성 샘플이 없다
- voice가 반드시 이미 있어야 한다
- stale voice가 나와도 재생성할 수 없다

### 13.3 그래서 필요한 별도 정책

`/text/translate`는 stale voice를 발견하면:

1. 기존 voice_id 삭제
2. workflow 실패 처리
3. `409`로 `/process` 재등록 유도

이 정책은 `/process`와 다르기 때문에 별도 graph인 `text_translate_graph.py`로 분리했다.

즉, graph를 분리한 이유는 단순 코드 분량이 아니라 `정책 차이를 구조로 명확히 표현하기 위해서`다.

---

## 14. 원문 언어 자동 감지 설계

이번 구조에서 중요한 개선 중 하나가 `원문 언어 자동 감지`다.

### 14.1 이전

기존 STT는 `language="ko"`로 고정되어 있었다.

즉, 시스템은 사실상 "입력은 한국어일 것"이라고 가정하고 있었다.

### 14.2 현재

현재 STT는 `response_format="verbose_json"`으로 받아서:

- 전사 텍스트
- 감지된 언어

를 함께 가져온다.

이 값은 다음처럼 흐른다.

1. `stt_service.py`에서 `TranscriptionResult` 생성
2. `nodes.py`의 `transcribe_audio`가 `detected_source_language`를 state에 기록
3. `nodes.py`의 `back_translate_text`가 해당 언어를 사용해 원문 언어 기준 역번역 수행
4. `finalize_response_metadata`가 `X-Detected-Source-Language` 헤더로 응답에 포함
5. `main.py`의 CORS expose headers에 해당 헤더 추가

### 14.3 의미

이제 프론트는 원문 언어를 굳이 고르게 하지 않아도 된다.

대신 서버가 감지한 원문 언어를 읽어:

- 자동 감지 결과 표시
- 잘못 감지됐을 때만 고급 옵션 제공

같은 UX로 확장할 수 있다.

중요한 점은 이게 "agent라서 자동으로 판단"하는 것이 아니라,  
`STT 단계에서 언어 감지를 수행하고 그 결과를 state로 흘려보내는 구조`라는 것이다.

또한 이 감지 언어는 단순 표시용이 아니라, 현재는 역번역 품질 검증에도 사용된다.
즉, 번역 결과를 무조건 한국어로 되돌리는 것이 아니라, 가능한 경우 원문과 같은 언어로 다시 번역해 의미 보존 여부를 확인한다.

---

## 15. 엔드포인트별 stale voice 정책 차이

이 아키텍처에서 아주 중요한 포인트다.

### `/process`

입력 음성이 있으므로 stale voice가 감지되면 복구 가능하다.

- `should_recreate_stale_voice = True`
- routing은 `recreate_voice`로 보낸다

### `/text/translate`

입력 텍스트만 있으므로 stale voice를 복구할 수 없다.

- `should_recreate_stale_voice = False`
- routing은 `clear_stale_voice`로 보낸다

### 왜 중요한가

이 차이는 단순 분기가 아니라 `업무 정책의 차이`다.

이 정책을 state와 routing으로 표현함으로써 다음을 얻었다.

- 공통 TTS node 재사용
- 정책 차이만 별도 제어
- endpoint별 if/except 중복 제거

이건 LangGraph 도입의 핵심 가치 중 하나다.

---

## 16. 에러 아키텍처

현재 에러는 세 층으로 나뉜다.

### 16.1 Service/Infra 에러

예:

- OpenAI 호출 실패
- ElevenLabs 호출 실패
- voice limit 초과
- TTS stream 오류

### 16.2 Workflow 에러

예:

- `INPUT_VALIDATION_ERROR`
- `STT_ERROR`
- `TRANSLATION_ERROR`
- `TTS_ERROR`
- `VOICE_LIMIT_REACHED`
- `VOICE_REGISTRATION_REQUIRED`

이건 `errors.py`가 담당한다.

### 16.3 HTTP 에러

endpoint는 workflow error code를 최종 HTTP status로 바꾼다.

예:

- `INPUT_VALIDATION_ERROR` -> `400`
- `VOICE_LIMIT_REACHED` -> `409`
- `VOICE_REGISTRATION_REQUIRED` -> `409`
- `TRANSLATION_ERROR` -> `502`

즉, "실패"를 단일 개념으로 취급하지 않고, 레이어별 의미를 분리한 구조다.

---

## 17. HTTP 계약과 내부 구현의 분리

아키텍처적으로 아주 중요한 원칙은 `외부 API 계약은 유지하고 내부 구현만 바꾼다`는 것이다.

현재 이 원칙에 따라 다음이 유지된다.

- endpoint 경로
- 요청 형식
- JWT 인증 방식
- `audio/mpeg` 응답
- 기존 헤더 체계
- 주요 상태 코드 의미

새로 추가된 것은 선택적 헤더뿐이다.

- `X-Detected-Source-Language`

즉, 프론트와 스프링 백엔드는 큰 구조 변경 없이 기존대로 붙을 수 있고,  
필요하면 새 헤더만 활용하면 된다.

이것이 점진적 리팩터링에서 중요한 이유다.

---

## 18. 테스트 전략

현재 테스트는 endpoint 회귀 테스트 중심이다.

파일:

- `tests/test_voice_process_endpoint.py`

현재 검증하는 것:

- `/process` 성공 응답
- `/process` workflow 실패 매핑
- `/process` glossary 입력 검증
- `/text/translate` 성공 응답
- `/text/translate` voice registration required 매핑

### 왜 endpoint 테스트부터 했는가

현재 가장 중요한 것은 "LangGraph로 바꾼 뒤에도 외부 동작이 깨지지 않았는가"다.

그래서 우선 아래를 보장하는 것이 중요했다.

- HTTP status 유지
- 헤더 유지
- 오디오 응답 유지
- 에러 메시지 의미 유지

이후에는 다음 테스트를 추가하는 것이 좋다.

- graph 단위 테스트
- node 단위 테스트
- stale voice recovery 시나리오 테스트
- source language detection state propagation 테스트

---

## 19. 지금 구조가 agent인가

엄밀히 말하면 아직은 `full agent`라기보다 `stateful orchestration workflow`다.

왜냐하면 현재는:

- 목표 기반 자유 planning을 하지는 않고
- 미리 정의된 node 집합을
- 미리 정의된 조건에 따라 실행하기 때문이다

하지만 agentic workflow로 갈 기반은 이미 생겼다.

예를 들면 이후 이런 걸 추가할 수 있다.

- source language classifier node
- domain policy loader node
- translation quality evaluator node
- 재번역 loop
- 모델 fallback
- human approval node

즉, 현재는 `workflow 중심`, 이후에는 `제한된 agentic behavior`로 확장 가능한 구조다.

---

## 20. 앞으로 확장 가능한 방향

현재 구조는 다음 확장에 유리하다.

### 20.1 원문 언어 자동 감지 고도화

- 지금은 STT가 감지한 언어를 사용
- 이후 감지 confidence 기반 fallback 가능

### 20.2 domain 정책 강화

- 단순 문자열 domain이 아니라 structured policy 사용
- domain별 glossary / tone / forbidden terms 관리

### 20.3 품질 평가 loop

- 번역 후 평가
- 기준 미달 시 재번역
- 다른 모델 fallback

### 20.4 `/text`도 graph 전환

아직 `/text`는 기존 구조다.

이를 옮기면 주요 엔드포인트 3개가 모두 같은 orchestration 패턴을 따르게 된다.

### 20.5 checkpoint / 장기 실행

LangGraph의 장점을 살려 긴 실행, 비동기 실행, resume 구조로 확장할 수 있다.

---

## 21. 이 아키텍처를 한 문장으로 요약하면

이 프로젝트는 `FastAPI endpoint가 얇은 transport layer 역할을 하고, LangGraph가 상태 기반 오케스트레이션을 담당하며, 서비스 계층이 실제 OpenAI/ElevenLabs 호출을 수행하는 멀티스텝 음성 번역 시스템`이다.

---

## 22. 면접/포트폴리오용 설명 예시

### 짧은 버전

기존 FastAPI endpoint 중심 파이프라인을 LangGraph 기반 상태 워크플로로 점진 전환해, 음성 처리, 번역, voice 관리, TTS, stale voice 복구 정책을 orchestration 계층으로 분리했다.

### 중간 버전

이 프로젝트는 음성 업로드부터 번역, voice cloning, TTS까지 여러 단계를 거치는 서버인데, 기존에는 endpoint 안에 절차형으로 로직이 몰려 있었다. 이를 해결하기 위해 state, node, routing, runner로 나눈 LangGraph 기반 구조를 도입했고, `/process`와 `/text/translate`를 이 구조로 전환했다. 특히 stale `voice_id` 처리처럼 엔드포인트별 정책 차이를 state와 routing으로 모델링했고, STT 자동 언어 감지 결과를 응답 헤더까지 전달하도록 설계했다.

### 깊은 버전

이 시스템은 단순 LLM 호출이 아니라, 입력 종류에 따라 voice 조회/생성, 오디오 전처리, STT, 번역, TTS, 복구 전략이 달라지는 상태 기반 워크플로다. 그래서 LangChain보다는 LangGraph를 orchestration 계층으로 채택했다. `Node`는 실제 작업 단위, `State`는 단계 간 공유 데이터, `Routing`은 정책 기반 분기, `Runner`는 graph 실행 어댑터 역할을 한다. 이 구조를 통해 외부 API 계약을 깨지 않고 내부 복잡도를 낮추고, 향후 언어 감지, 도메인 정책, 품질 루프, fallback을 추가할 수 있는 기반을 만들었다.

---

## 23. 결론

현재 구조의 핵심 가치는 다음 세 가지다.

1. 외부 계약을 유지하면서 내부 오케스트레이션을 분리했다
2. endpoint별 정책 차이를 graph state와 routing으로 모델링했다
3. 앞으로 더 복잡한 AI 워크플로로 확장할 수 있는 기반을 만들었다

즉, 이 프로젝트는 이제 단순 FastAPI endpoint 묶음이 아니라,  
`명시적인 상태 기반 음성 번역 워크플로 시스템`으로 진화한 상태라고 볼 수 있다.

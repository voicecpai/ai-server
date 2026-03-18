# LangGraph 전환 설계 보고서

## 1. 문서 목적

이 문서는 현재 `FastAPI + OpenAI + ElevenLabs` 기반 음성 통역 서버를 `LangGraph` 중심 구조로 재설계할지 판단하고, 실제로 전환한다면 어떤 방식이 가장 합리적인지 정리한 상세 설계 보고서다.

이 문서는 다음 질문에 답한다.

1. 현재 프로젝트는 agent인가, 아니면 파이프라인인가
2. LangGraph를 도입해야 한다면 왜 필요한가
3. 무엇을 바꾸고 무엇은 유지해야 하는가
4. 어떤 상태(state), 노드(node), 엣지(edge)로 그래프를 설계해야 하는가
5. 실제 마이그레이션은 어떤 순서로 진행해야 하는가
6. 운영, 장애 복구, 추적성, 비용 통제 측면에서 어떤 이점과 리스크가 있는가

---

## 2. 현재 프로젝트 진단

### 2.1 현재 구조의 성격

현재 프로젝트는 명확하게 말하면 `agent`보다는 `조건 분기가 있는 순차 파이프라인`이다.

현재 핵심 흐름은 다음과 같다.

1. 오디오 파일 업로드
2. 필요 시 WebM -> WAV 변환
3. STT 수행
4. 번역 수행
5. 사용자 `voice_id` 조회
6. 없으면 ElevenLabs에 음성 클론 생성
7. 있으면 재사용
8. TTS 수행
9. stale `voice_id`이면 재생성 후 재시도

이 구조는 분기는 있지만, 목표를 위해 도구를 스스로 선택하거나 계획을 수정하는 일반적인 agent 구조는 아니다. 입력이 오면 거의 고정된 순서로 처리한다.

현재 흐름을 보여주는 대표 파일:

- `app/api/v1/endpoints/voice_translation.py`
- `app/services/stt_service.py`
- `app/services/translation_service.py`
- `app/services/voice_service.py`

### 2.2 현재 구현의 장점

현재 구조의 장점도 분명하다.

- 단순하다
- 디버깅이 쉽다
- API 단위로 이해하기 쉽다
- 외부 서비스가 적고 흐름이 짧을 때는 오버엔지니어링이 없다

즉, 현재 코드가 틀렸다는 뜻이 아니다. 지금 구조는 현재 복잡도에 대해 충분히 실용적이다.

### 2.3 현재 구조의 한계

하지만 현재 구조는 다음과 같은 요구가 커질수록 관리 비용이 급격히 올라간다.

- 단계별 재시도 정책이 달라질 때
- 번역 품질 검증 후 재번역 루프가 필요할 때
- 언어 자동 감지, 도메인 라우팅, glossary 보강, human review 같은 분기가 늘어날 때
- `/process`, `/text`, `/text/translate` 흐름이 서로 비슷하지만 조금씩 달라서 중복이 커질 때
- 상태 추적, step-level logging, checkpointing, resume가 필요할 때
- 실패 지점별 fallback이 필요할 때

현재 구조에서는 이런 요구가 늘수록 endpoint 함수 내부의 `try/except`, `if/else`, 중복 분기, 임시 변수 관리가 계속 비대해진다.

---

## 3. 이 프로젝트를 agent라고 볼 수 있는가

### 3.1 짧은 결론

엄밀하게는 아니다. 다만 `agentic workflow`로 발전할 가능성은 있다.

### 3.2 왜 agent가 아닌가

일반적으로 agent라고 부르려면 아래 성질이 어느 정도 필요하다.

- 목표 기반 실행
- 현재 상태를 보고 다음 행동을 동적으로 선택
- 여러 도구 중 어떤 것을 쓸지 자율적으로 결정
- 실행 결과를 다시 평가하고 계획을 수정
- 경우에 따라 여러 단계의 reasoning loop 존재

현재 프로젝트는 아래에 가깝다.

- 입력이 정해지면 흐름이 대부분 고정
- 분기는 주로 예외 처리와 캐시 조회 수준
- 번역 모델, STT 모델, TTS 경로를 자율적으로 선택하지 않음
- 품질 평가 후 다시 계획하는 loop 없음

즉, 현재는 `workflow orchestration` 문제이지, `full agent autonomy` 문제는 아니다.

### 3.3 그런데 왜 LangGraph를 논의할 수 있는가

LangGraph는 agent만을 위한 도구가 아니다. 오히려 복잡한 상태 기반 워크플로를 다루는 데 강하다.

이 프로젝트는 이미 아래 특징을 갖기 시작했다.

- 상태가 있다: `user_id`, `voice_id`, `source_text`, `translated_text`, `back_translated_text`, `audio_bytes`, `domain`, `glossary`
- 조건 분기가 있다: 기존 `voice_id` 재사용 여부, stale voice 복구 여부, 오디오 변환 필요 여부
- 단계별 실패 복구가 필요하다
- 앞으로 분기가 늘어날 가능성이 높다

즉, 지금 당장은 "agent"가 아니라도 `LangGraph`는 유효한 선택지가 될 수 있다.

---

## 4. LangGraph를 도입해야 하는 이유

### 4.1 핵심 이유

LangGraph의 가장 큰 장점은 `상태 전이와 분기 로직을 코드 구조로 명확하게 표현`할 수 있다는 점이다.

현재 endpoint 함수 내부에 섞여 있는 다음 관심사를 분리할 수 있다.

- 입력 정규화
- 파일 전처리
- STT
- 번역
- voice 조회/생성
- TTS
- 오류 분기
- 재시도
- 후처리

이것은 단순히 "프레임워크를 바꾼다"가 아니라, `비즈니스 흐름의 표현 방식을 함수형 순차 코드에서 상태 그래프로 바꾼다`는 의미다.

### 4.2 구체적인 기대 효과

#### 1. 흐름 가시성 향상

지금은 endpoint 함수 안에서 흐름을 따라가야 한다. LangGraph에서는 노드와 엣지가 곧 처리 설계 문서가 된다.

#### 2. 조건 분기 정규화

지금은 분기가 코드 여기저기에 흩어져 있다. LangGraph에서는 아래처럼 선언적으로 모델링할 수 있다.

- `needs_audio_conversion`
- `has_existing_voice_id`
- `voice_stale`
- `needs_back_translation`
- `needs_quality_retry`

#### 3. 재시도와 복구 전략 분리

예를 들어 다음을 독립적으로 다룰 수 있다.

- STT 실패 시 즉시 종료
- 번역 실패 시 모델 fallback
- TTS에서 stale voice면 `recreate_voice -> retry_tts`
- voice limit 초과면 사용자에게 명확한 종료 상태 반환

#### 4. 확장성

앞으로 아래 기능을 추가하기 쉬워진다.

- 언어 자동 감지 노드
- domain classifier 노드
- glossary retrieval 노드
- translation quality evaluator 노드
- fallback translation provider 노드
- human approval 노드
- logging/telemetry 노드

#### 5. 체크포인트 및 재개

향후 요청이 길어지거나 비동기 작업이 섞이면 checkpointing이 유용해진다. LangGraph는 이 방향과 잘 맞는다.

### 4.3 LangGraph를 도입하지 말아야 하는 경우

반대로 아래가 목표라면 LangGraph는 과하다.

- 단순 API 2~3개만 유지하면 충분한 경우
- 분기가 더 늘 계획이 없는 경우
- 장애 복구를 endpoint 수준 `try/except`로도 충분히 감당 가능한 경우
- 팀이 새 추상화를 감당할 여력이 없는 경우

즉, LangGraph는 "무조건 현대적이라서" 쓰는 도구가 아니다. `상태 기반 오케스트레이션이 실제 문제인 경우`에만 가치가 크다.

---

## 5. 이 프로젝트에서 가장 좋은 도입 방식

### 5.1 권장 결론

이 프로젝트에서는 `전면 교체`가 아니라 `오케스트레이션 계층만 LangGraph로 도입`하는 방식이 가장 적절하다.

### 5.2 왜 전면 교체가 아니라 부분 도입인가

현재 `stt_service`, `translation_service`, `voice_service`, `audio_service`는 이미 역할이 비교적 분리되어 있다.

이 서비스들은 다음과 같은 성격을 가진다.

- 외부 API 호출 담당
- 구현 디테일이 서비스별로 명확함
- 테스트 범위가 비교적 분리 가능함

따라서 이 계층은 유지하고, LangGraph는 그 위에서 `어떤 순서로 어떤 서비스를 호출할지`만 조정하는 편이 좋다.

좋은 전환 방식은 다음과 같다.

- `services/`는 최대한 유지
- `graphs/` 계층을 새로 추가
- endpoint는 입력 파싱과 HTTP 응답만 담당
- 실제 비즈니스 흐름은 graph 실행으로 위임

### 5.3 권장 아키텍처

권장 디렉터리 예시는 다음과 같다.

```text
app/
  api/
    v1/
      endpoints/
        voice_translation.py
  graphs/
    state.py
    types.py
    common_nodes.py
    voice_process_graph.py
    text_to_voice_graph.py
    text_translate_graph.py
    routing.py
    errors.py
  services/
    audio_service.py
    stt_service.py
    translation_service.py
    voice_service.py
    voice_store.py
```

이 구조의 원칙은 간단하다.

- `services/`: 외부 API 및 저장소 연동
- `graphs/`: 상태 전이, 분기, fallback, 재시도, 후처리
- `endpoints/`: HTTP 입출력 경계

---

## 6. 현재 기능을 LangGraph 관점으로 재해석

### 6.1 `/api/v1/voice/process`

현재 이 API는 가장 복잡하며, LangGraph 도입 1순위다.

실제 의미는 아래와 같다.

1. 요청 수신
2. 오디오 파일 저장
3. 오디오 포맷 판별
4. 필요 시 변환
5. STT
6. glossary 파싱
7. 번역
8. 원문 언어 기준 역번역
9. voice 조회
10. 없으면 생성
11. TTS 시도
12. stale voice면 재생성
13. TTS 재시도
14. 응답 메타데이터 구성
15. 임시 파일 정리

이건 이미 사실상 작은 상태 머신이다.

### 6.2 `/api/v1/voice/text`

이 흐름은 더 단순하다.

1. 요청 텍스트 검증
2. `voice_id` 조회
3. 없으면 종료
4. TTS
5. stale이면 voice 매핑 제거 후 종료 또는 재등록 유도

이는 별도 그래프로 분리하는 것이 좋다.

### 6.3 `/api/v1/voice/text/translate`

이 흐름은 중간 정도 복잡도다.

1. 입력 텍스트 검증
2. `voice_id` 조회
3. 번역
4. 원문 언어 기준 역번역
5. TTS
6. stale voice 처리

이 역시 `/process`와 일부 노드를 공유하되 독립 그래프로 두는 편이 좋다.

---

## 7. 목표 설계 원칙

### 7.1 설계 원칙 1: 기존 서비스 함수 재사용

LangGraph 도입의 목적은 서비스 함수를 전부 갈아엎는 것이 아니다. 기존 함수는 가능한 한 재사용한다.

예를 들면 다음 함수들은 거의 그대로 쓸 수 있다.

- `audio_service.convert_webm_to_wav`
- `stt_service.transcribe_audio`
- `translation_service.translate_text`
- `translation_service.back_translate_text`
- `voice_service.get_voice_id_for_user`
- `voice_service.get_or_create_voice_id`
- `voice_service.recreate_voice_id`
- `voice_service.stream_speech`

### 7.2 설계 원칙 2: HTTP와 워크플로 분리

FastAPI endpoint는 아래만 해야 한다.

- 인증
- 요청 파싱
- 파일 저장
- graph input state 생성
- graph 실행
- graph 결과를 HTTP 응답으로 변환

비즈니스 상태 전이 로직은 endpoint 밖으로 내보내야 한다.

### 7.3 설계 원칙 3: 상태를 명시적으로 관리

현재는 로컬 변수로 흩어진 값들을 공통 `State` 객체로 관리해야 한다.

이것이 LangGraph 도입의 핵심이다.

### 7.4 설계 원칙 4: "에이전트화"는 나중에

처음부터 self-reflective agent를 만들 필요는 없다.

1단계에서는 deterministic workflow로 시작해야 한다.

즉, 처음부터 다음 같은 것은 넣지 않는 것이 좋다.

- 무제한 reasoning loop
- 모델이 임의로 도구를 선택하는 자율 실행
- 필요 이상으로 많은 planner/executor 분리

이 프로젝트는 우선 `robust workflow`가 필요하지 `open-ended agent`가 필요한 것은 아니다.

---

## 8. 권장 State 설계

### 8.1 왜 State 설계가 중요하나

LangGraph에서 가장 중요한 것은 state다. 노드보다 state가 먼저다. state가 흔들리면 그래프도 흔들린다.

### 8.2 권장 공통 State 예시

아래는 가장 현실적인 공통 상태 예시다.

```python
from typing import Any, Literal, TypedDict


class VoiceWorkflowState(TypedDict, total=False):
    request_id: str
    route: Literal["process", "text", "text_translate"]

    user_id: str

    input_text: str
    target_lang: str
    domain: str | None
    glossary_terms: list[dict[str, Any]]

    original_filename: str
    original_ext: str
    temp_path: str
    wav_path: str | None
    voice_sample_path: str | None

    source_text: str
    translated_text: str
    back_translated_text: str

    voice_id: str | None
    voice_id_source: Literal["cache", "cloned", "recreated"] | None

    audio_bytes: bytes

    should_convert_audio: bool
    should_back_translate: bool
    needs_voice_clone: bool
    stale_voice_detected: bool

    status: Literal["running", "completed", "failed"]
    error_code: str | None
    error_message: str | None

    logs: list[str]
    metrics: dict[str, Any]
```

### 8.3 상태 필드 설계 기준

필드는 아래 기준으로 나눠야 한다.

#### 입력 필드

- 외부 요청에서 직접 들어온 값
- 예: `input_text`, `target_lang`, `domain`, `glossary_terms`

#### 실행 중 생성 필드

- 노드가 계산한 중간 결과
- 예: `source_text`, `translated_text`, `voice_id`

#### 제어 플래그

- 다음 분기를 결정하는 필드
- 예: `should_convert_audio`, `needs_voice_clone`, `stale_voice_detected`

#### 오류 및 관측 필드

- 운영 중 디버깅과 추적을 위한 필드
- 예: `error_code`, `error_message`, `logs`, `metrics`

### 8.4 상태 설계에서 피해야 할 것

- 모든 것을 state에 넣는 것
- 외부 API client 인스턴스를 state에 넣는 것
- 파일 핸들 같은 비직렬화 객체를 state에 넣는 것
- 큰 바이너리를 장기 checkpoint 대상으로 넣는 것

특히 `audio_bytes`는 필요할 때만 보관하고, 장기 저장이 필요하면 객체 스토리지나 임시 파일 경로를 저장하는 방식이 낫다.

---

## 9. 노드 설계

### 9.1 핵심 아이디어

각 노드는 "작고 단일 책임"이어야 한다. node 하나가 endpoint 하나가 되면 안 된다.

좋은 노드는 아래 질문에 답할 수 있어야 한다.

- 이 노드가 하는 일은 한 문장으로 설명 가능한가
- 입력과 출력이 명확한가
- 실패 시 어떤 상태를 남기는가
- 테스트가 독립적으로 가능한가

### 9.2 `/process`용 권장 노드

#### 1. `initialize_process_request`

역할:

- 기본 state 초기화
- `route="process"` 설정
- 로그/metrics 초기화

입력:

- `user_id`, `target_lang`, `domain`, `glossary_terms`, 파일 경로

출력:

- 초기 state

#### 2. `detect_audio_format`

역할:

- 파일 확장자 확인
- 변환 필요 여부 판단

출력:

- `should_convert_audio`
- `voice_sample_path` 초기값

#### 3. `convert_audio_if_needed`

역할:

- WebM이면 WAV 변환

출력:

- `wav_path`
- `voice_sample_path`

#### 4. `transcribe_audio`

역할:

- STT 실행

출력:

- `source_text`

예외:

- 빈 텍스트면 종료

#### 5. `translate_text`

역할:

- `source_text`를 `target_lang`으로 번역
- `domain`, `glossary_terms` 반영

출력:

- `translated_text`

#### 6. `back_translate_text`

역할:

- 번역 결과를 원문 언어로 다시 번역

출력:

- `back_translated_text`

비고:

- 가능하면 `detected_source_language`를 우선 사용하고, 없으면 원문 텍스트를 참고하는 편이 좋다
- 이 단계는 품질 점검 목적이라면 선택적 노드로 둘 수 있다

#### 7. `resolve_voice_id`

역할:

- 사용자 voice mapping 조회
- existing voice 존재 여부 결정

출력:

- `voice_id`
- `needs_voice_clone`

#### 8. `clone_voice`

역할:

- voice가 없을 때 ElevenLabs에 신규 생성

출력:

- `voice_id`
- `voice_id_source="cloned"`

#### 9. `synthesize_speech`

역할:

- `translated_text`와 `voice_id`로 TTS 수행

출력:

- `audio_bytes`

예외:

- stale voice면 `stale_voice_detected=True`
- 기타 TTS 실패는 종료

#### 10. `recreate_voice`

역할:

- stale voice일 때 매핑 제거 후 재생성

출력:

- 새 `voice_id`
- `voice_id_source="recreated"`

#### 11. `finalize_response_metadata`

역할:

- 응답 헤더에 넣을 값 정리
- 최종 결과 상태 구성

#### 12. `cleanup_temp_files`

역할:

- 임시 파일 삭제

주의:

- cleanup은 성공/실패와 무관하게 실행되어야 한다

#### 13. `handle_failure`

역할:

- 예외를 사용자용 오류 상태로 변환
- `status="failed"` 설정

### 9.3 `/text`용 권장 노드

- `initialize_text_request`
- `validate_text_input`
- `resolve_existing_voice`
- `synthesize_text_to_speech`
- `handle_stale_voice`
- `finalize_response_metadata`

### 9.4 `/text/translate`용 권장 노드

- `initialize_text_translate_request`
- `validate_text_translate_input`
- `resolve_existing_voice`
- `translate_text`
- `back_translate_text`
- `synthesize_speech`
- `handle_stale_voice`
- `finalize_response_metadata`

---

## 10. 엣지와 분기 설계

### 10.1 `/process` 그래프 개념도

아래는 가장 중요한 `/process` 플로우의 개념도다.

```text
START
  -> initialize_process_request
  -> detect_audio_format
  -> [should_convert_audio?]
       yes -> convert_audio_if_needed
       no  -> transcribe_audio
  -> transcribe_audio
  -> translate_text
  -> [should_back_translate?]
       yes -> back_translate_text
       no  -> resolve_voice_id
  -> resolve_voice_id
  -> [needs_voice_clone?]
       yes -> clone_voice
       no  -> synthesize_speech
  -> synthesize_speech
  -> [stale_voice_detected?]
       yes -> recreate_voice -> synthesize_speech
       no  -> finalize_response_metadata
  -> cleanup_temp_files
  -> END
```

### 10.2 분기 조건 예시

```python
def route_after_audio_detection(state: VoiceWorkflowState) -> str:
    return "convert_audio_if_needed" if state["should_convert_audio"] else "transcribe_audio"


def route_after_voice_lookup(state: VoiceWorkflowState) -> str:
    return "clone_voice" if state["needs_voice_clone"] else "synthesize_speech"


def route_after_tts(state: VoiceWorkflowState) -> str:
    return "recreate_voice" if state.get("stale_voice_detected") else "finalize_response_metadata"
```

### 10.3 중요한 원칙

분기 함수는 가능한 한 `state flag만 보고 판단`해야 한다. 외부 API를 다시 호출하는 판단 로직이 분기 함수 안에 들어가면 설계가 흐려진다.

---

## 11. 예외 처리 전략

### 11.1 현재 구조의 문제

현재는 예외 처리와 비즈니스 로직이 endpoint에 많이 섞여 있다. LangGraph 전환 시 가장 먼저 정리해야 할 부분이다.

### 11.2 권장 오류 분류

오류는 최소한 아래처럼 분류하는 것이 좋다.

- `INPUT_VALIDATION_ERROR`
- `AUDIO_CONVERSION_ERROR`
- `STT_ERROR`
- `TRANSLATION_ERROR`
- `VOICE_LIMIT_REACHED`
- `VOICE_NOT_FOUND`
- `TTS_ERROR`
- `INTERNAL_ERROR`

### 11.3 권장 예외 처리 원칙

#### 원칙 1. 서비스는 도메인 예외를 던진다

예:

- `VoiceNotFoundError`
- `VoiceLimitReachedError`
- `TranslationServiceError`

#### 원칙 2. 그래프는 예외를 상태로 변환한다

즉, 그래프는 단순히 `throw`만 하지 말고 아래를 채워야 한다.

- `status`
- `error_code`
- `error_message`

#### 원칙 3. endpoint는 상태를 HTTP로 변환한다

예:

- `VOICE_LIMIT_REACHED` -> `409`
- `TRANSLATION_ERROR` -> `502`
- `INPUT_VALIDATION_ERROR` -> `400`

### 11.4 stale voice 처리

현재 시스템에서 가장 특징적인 복구 로직은 stale `voice_id` 처리다. 이것은 LangGraph에서 매우 잘 표현된다.

권장 흐름:

1. `synthesize_speech` 시도
2. `VoiceNotFoundError` 감지
3. `stale_voice_detected=True`
4. `recreate_voice`
5. `synthesize_speech` 재시도
6. 재시도 실패 시 종료

이 패턴은 endpoint 내부 `except`보다 그래프 분기로 표현하는 편이 훨씬 명확하다.

---

## 12. 관측성, 로깅, 추적성

### 12.1 왜 필요한가

LangGraph 도입의 실질적 가치 중 하나는 "단계 단위 추적"이다. 외부 AI API가 많을수록 전체 요청이 왜 실패했는지 파악하기 어려워진다.

### 12.2 권장 로그 전략

각 노드 실행마다 아래를 기록하는 것이 좋다.

- `request_id`
- `user_id`
- `route`
- `node_name`
- `started_at`
- `finished_at`
- `duration_ms`
- `success/failure`
- `error_code`

### 12.3 상태에 logs를 둘 것인가

간단한 문자열 로그 배열 정도는 괜찮다. 하지만 실제 운영 로그는 애플리케이션 로거와 APM에 남기는 것이 더 낫다.

즉:

- state의 `logs`: 디버깅 보조용
- 실제 운영 로그: `logging`, OpenTelemetry, Datadog, LangSmith 등

### 12.4 LangSmith 연동 가능성

LangGraph를 도입하면 향후 LangSmith 같은 추적 도구와의 결합도 쉬워진다. 다만 초기 단계에서는 필수는 아니다.

---

## 13. 체크포인트와 재개

### 13.1 지금 당장 필수인가

아직은 필수는 아니다. 현재 요청은 비교적 짧고 동기 처리다.

### 13.2 그래도 설계상 고려할 이유

향후 다음이 생기면 중요해진다.

- 비동기 작업 큐 도입
- 긴 오디오 파일 처리
- 사람 승인 단계
- 외부 API 장애 후 재개
- 사용자가 결과를 나중에 조회하는 구조

### 13.3 권장 전략

1단계:

- checkpoint 없이 동기 graph 실행

2단계:

- Redis/Postgres 기반 checkpoint store 도입

3단계:

- 장기 실행 워크플로와 resume 지원

즉, 처음부터 무겁게 가기보다는 점진적으로 간다.

---

## 14. 도메인(domain) 기능의 재설계 방향

### 14.1 현재 상태

현재 `domain`은 번역 프롬프트에 "도메인은 X야"를 추가하는 수준이다. 이것만으로도 기본적인 뉘앙스 제어는 가능하지만, 실제로는 약한 신호다.

### 14.2 LangGraph 도입 후 개선 방향

향후 아래와 같은 구조로 발전시킬 수 있다.

1. `normalize_domain_input`
2. `classify_or_validate_domain`
3. `load_domain_policy`
4. `load_domain_glossary`
5. `translate_with_domain_context`
6. `evaluate_domain_terminology_quality`

### 14.3 실무적으로 더 나은 방향

도메인을 문자열 하나로 처리하는 대신, 아래처럼 구조화된 정책으로 바꾸는 것이 좋다.

```python
class DomainPolicy(TypedDict):
    domain_name: str
    style_rules: list[str]
    glossary_terms: list[dict[str, str]]
    forbidden_terms: list[str]
    output_tone: str
```

그러면 LangGraph 노드는 단순히 `domain` 문자열이 아니라 `domain_policy`를 state에 주입받아 번역한다.

### 14.4 결론

LangGraph를 도입하는 진짜 이유 중 하나는 이런 `도메인별 전처리/정책/용어집/평가` 흐름을 점점 복잡하게 만들 수 있기 때문이다.

---

## 15. 실제 코드 구조 제안

### 15.1 `state.py`

공통 상태 타입 정의.

```python
from typing import Any, Literal, TypedDict


class VoiceWorkflowState(TypedDict, total=False):
    request_id: str
    route: Literal["process", "text", "text_translate"]
    user_id: str
    input_text: str
    target_lang: str
    domain: str | None
    glossary_terms: list[dict[str, Any]]
    temp_path: str
    wav_path: str | None
    voice_sample_path: str | None
    source_text: str
    translated_text: str
    back_translated_text: str
    voice_id: str | None
    voice_id_source: str | None
    should_convert_audio: bool
    should_back_translate: bool
    needs_voice_clone: bool
    stale_voice_detected: bool
    audio_bytes: bytes
    status: str
    error_code: str | None
    error_message: str | None
    metrics: dict[str, Any]
```

### 15.2 `common_nodes.py`

공유 노드를 둔다.

- glossary 파싱
- back translation
- voice 조회
- stale voice 처리
- response metadata 생성

### 15.3 `voice_process_graph.py`

`/process` 전용 그래프 빌더를 둔다.

```python
from langgraph.graph import END, START, StateGraph

from app.graphs.state import VoiceWorkflowState
from app.graphs.nodes import (
    initialize_process_request,
    detect_audio_format,
    convert_audio_if_needed,
    transcribe_audio,
    translate_text,
    back_translate_text,
    resolve_voice_id,
    clone_voice,
    synthesize_speech,
    recreate_voice,
    finalize_response_metadata,
    cleanup_temp_files,
)
from app.graphs.routing import (
    route_after_audio_detection,
    route_after_voice_lookup,
    route_after_tts,
    route_after_translation,
)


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
```

### 15.4 `routing.py`

조건 분기 함수만 모아둔다. 그래프 구조를 읽기 쉽게 하기 위해서다.

### 15.5 `errors.py`

그래프와 서비스 간 예외 매핑을 둔다.

예:

- service exception -> graph status
- graph status -> HTTP status code

---

## 16. endpoint 리팩터링 방향

### 16.1 현재 endpoint의 역할 축소

현재 `voice_translation.py`는 너무 많은 일을 한다. LangGraph 도입 후 endpoint는 아래 수준으로 축소되어야 한다.

```python
@router.post("/process")
def process_voice_translation(...):
    user_id = current_user["id"]
    temp_path, ext = save_upload_file(audio)
    glossary_terms = parse_glossary_input(glossary_json)

    initial_state = {
        "request_id": uuid.uuid4().hex[:8],
        "route": "process",
        "user_id": user_id,
        "target_lang": target_lang,
        "domain": domain,
        "glossary_terms": glossary_terms,
        "temp_path": temp_path,
        "original_ext": ext,
        "should_back_translate": True,
        "status": "running",
    }

    result = voice_process_graph.invoke(initial_state)
    return build_http_response_from_state(result)
```

이렇게 되면 endpoint는 읽기 쉬워지고, 테스트 대상도 명확해진다.

### 16.2 테스트도 쉬워진다

지금은 endpoint 테스트를 해야 전체 흐름 검증이 된다. LangGraph로 분리하면 다음이 가능하다.

- node 단위 단위 테스트
- graph 단위 통합 테스트
- endpoint는 request/response 얇은 테스트

---

## 17. 마이그레이션 단계 제안

### 17.1 0단계: 사전 정리

먼저 다음을 정리하는 것이 좋다.

- 예외 타입 정규화
- 서비스 함수 시그니처 정리
- 로깅 형식 정리
- dependency 관리 정리

참고로 현재 저장소는 `pyproject.toml`과 실제 코드 의존성 방향이 다소 불일치한다. `pyproject.toml`은 `slack-bot` 중심 메타데이터가 남아 있고, 실제 실행 의존성은 `requirements.txt`가 더 가깝다. LangGraph 도입 전 패키지 관리 기준을 먼저 통일하는 것이 좋다.

### 17.2 1단계: 그래프 없이 state object 도입

바로 LangGraph를 넣기 전에, 먼저 endpoint 내부 로컬 변수들을 `state dict`로 묶는 리팩터링을 해도 좋다.

이 단계 목적:

- 어떤 상태가 실제로 필요한지 명확화
- 노드 분리 전 인터페이스 안정화

### 17.3 2단계: `/process`만 LangGraph 전환

가장 복잡한 `/process`를 먼저 옮긴다. 이 단계만으로도 효과가 크다.

왜 `/process`부터인가:

- 가장 분기가 많다
- 파일 처리, STT, 번역, voice clone, TTS가 모두 모여 있다
- stale voice 재시도까지 포함한다

### 17.4 3단계: `/text/translate` 전환

공통 노드를 재사용하면서 두 번째 그래프로 옮긴다.

### 17.5 4단계: `/text` 전환

가장 단순한 그래프이므로 마지막에 옮겨도 된다.

### 17.6 5단계: 품질 루프와 fallback 추가

이 단계부터 비로소 agentic workflow 느낌이 강해진다.

예:

- 번역 품질 평가
- 기준 미달 시 재번역
- 모델 fallback
- domain 보강

---

## 18. 언제부터 "agent"라고 부를 수 있을까

LangGraph로 옮긴다고 바로 agent가 되는 것은 아니다.

이 프로젝트가 실질적으로 agent 성격을 가지려면 다음 중 일부가 있어야 한다.

### 18.1 번역 전략 선택

- 입력 길이
- 대상 언어
- domain
- glossary 존재 여부
- 품질 기준

을 보고 모델이 다음 전략 중 하나를 선택한다.

- 단순 직번역
- 도메인 기반 번역
- glossary 강화 번역
- 재번역
- 다른 모델 fallback

### 18.2 품질 평가 루프

예:

1. 번역
2. 평가
3. 점수 낮으면 재번역
4. 다시 평가

이런 loop가 들어오면 agentic 성격이 강해진다.

### 18.3 사용자 맥락 기반 판단

예:

- 이 사용자는 의료 통역 빈도가 높음
- 이 domain에서는 공식 용어 우선
- 이 언어 조합에서는 더 느리지만 정확한 모델 사용

이런 정책적 의사결정이 들어오면 agent에 가까워진다.

### 18.4 하지만 주의할 점

음성 통역 서비스는 결과 안정성이 중요하다. 따라서 agent화를 하더라도 `자율성`보다 `통제된 정책 기반 의사결정`이 더 중요하다.

즉, recommendation은 다음과 같다.

- 초기: deterministic workflow
- 중기: policy-driven adaptive workflow
- 후기: 제한된 agentic loop

---

## 19. 성능, 비용, 운영 관점 평가

### 19.1 성능

LangGraph 자체가 STT/TTS를 빠르게 만들지는 않는다. 실제 지연시간 대부분은 외부 API 호출이 차지한다.

따라서 성능 향상은 아래에서 나온다.

- 불필요한 재호출 제거
- 실패 시 정밀한 재시도
- 병렬 가능한 작업의 명확화
- 품질 검증 노드를 선택적으로만 실행

### 19.2 비용

잘 설계하면 비용 절감 가능성이 있다.

- 불필요한 back translation 비활성화
- 특정 domain에서만 glossary retrieval 수행
- 길이/언어별 모델 라우팅

반대로 잘못 설계하면 비용이 늘 수 있다.

- 과도한 평가 루프
- 무분별한 재시도
- 필요 없는 agent loop

### 19.3 운영성

운영 측면에서는 장점이 크다.

- 실패 지점 식별이 쉬움
- 노드별 SLA 측정 가능
- 복구 로직이 코드 구조에 반영됨

---

## 20. 테스트 전략

### 20.1 노드 단위 테스트

예:

- `detect_audio_format`는 확장자만 보고 정확히 분기하는지
- `resolve_voice_id`는 기존 값 존재 시 clone으로 가지 않는지
- `synthesize_speech`가 stale voice 예외를 state flag로 바꾸는지

### 20.2 그래프 단위 테스트

예:

- 정상 `/process` 플로우
- 기존 voice 재사용 플로우
- stale voice 재생성 플로우
- voice limit 초과 플로우
- 빈 STT 결과 플로우

### 20.3 endpoint 테스트

여기서는 최소한만 확인한다.

- 인증 통과 여부
- multipart/json 파싱 여부
- graph 결과를 HTTP 응답으로 잘 변환하는지

### 20.4 mocking 전략

외부 API는 `services` 계층에서 mocking하는 것이 가장 낫다. graph 노드 자체는 service call 결과를 조합하는 레이어가 되어야 한다.

---

## 21. 권장 구현 순서

실무적으로는 다음 순서를 권장한다.

1. `LangGraph`와 관련 의존성 추가
2. `graphs/state.py` 작성
3. `resolve_voice_id`, `translate_text`, `synthesize_speech` 같은 핵심 노드를 wrapper 형태로 작성
4. `/process` 그래프 작성
5. endpoint에서 `/process`만 graph 호출로 전환
6. 정상/에러 케이스 테스트 추가
7. `/text/translate` 전환
8. `/text` 전환
9. domain policy, quality evaluation, fallback 로직 추가

---

## 22. 최종 권고안

### 22.1 결론

이 프로젝트는 현재 시점에서 `full autonomous agent`로 볼 필요는 없다. 하지만 `상태 기반 워크플로`로는 이미 충분히 복잡해지고 있으며, LangGraph 도입 가치가 있다.

### 22.2 가장 중요한 판단

가장 좋은 방향은 다음이다.

- 기존 `services` 계층은 유지
- `LangGraph`는 orchestration 계층으로 도입
- 가장 먼저 `/process`에만 적용
- 초기에는 deterministic workflow로 시작
- 이후 domain policy, quality loop, fallback을 점진적으로 추가

### 22.3 한 문장 요약

이 프로젝트는 지금 당장 "agent"라고 부르기보다는, `LangGraph로 구조화하기 좋은 멀티스텝 음성 통역 워크플로`라고 보는 것이 가장 정확하다.

---

## 23. 바로 실행 가능한 다음 액션

가장 현실적인 다음 작업은 아래 셋 중 하나다.

1. `LangGraph` 의존성 추가와 폴더 구조 생성
2. `/process` 전용 그래프 초안 코드 작성
3. 현재 endpoint를 graph 호출 방식으로 리팩터링 시작

이 문서 기준으로 실제 구현을 시작한다면, 첫 번째 목표는 "새 기능 추가"가 아니라 "현재 동작을 유지한 채 orchestration 구조만 분리"하는 것이다. 그 다음에야 진짜 agentic 기능을 올리는 것이 맞다.

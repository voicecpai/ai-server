# LangGraph 도입 1단계 작업 기록

## 1. 문서 목적

이 문서는 음성 통역 서버 프로젝트에 `LangGraph`를 도입하기 위해 진행한 첫 번째 작업을 정리한 기록이다.

이 기록의 목적은 두 가지다.

1. 나중에 실제 구현을 이어갈 때 기준 문서로 사용하기
2. 면접, 포트폴리오, 기술 회고에서 "왜 이런 순서로 설계했고 무엇을 먼저 바꿨는지" 설명할 수 있도록 남기기

이 단계에서는 기능을 한꺼번에 바꾸지 않았다. 대신, 기존 동작을 깨지 않으면서 `LangGraph`를 붙일 수 있는 구조를 먼저 만들었다.

즉, 이번 작업은 "리팩터링을 위한 기반 공사"에 해당한다.

---

## 2. 작업 배경

현재 프로젝트는 다음 흐름을 가진다.

1. 오디오 업로드
2. 필요 시 WebM -> WAV 변환
3. STT
4. 번역
5. 사용자 `voice_id` 조회 또는 생성
6. TTS
7. stale `voice_id` 복구

이 구조는 동작 자체는 명확하지만, 점점 복잡도가 올라갈 가능성이 있다.

- 도메인별 번역 정책 추가
- glossary 강화
- 번역 품질 평가 후 재시도
- 모델 fallback
- 단계별 추적과 로깅 강화
- 상태 기반 분기 증가

이런 요구가 들어오면 기존 endpoint 중심 구조는 빠르게 비대해진다. 그래서 이번 단계에서는 기존 서비스 로직을 유지하면서, 그 위에 `상태 기반 orchestration 계층`을 얹을 준비를 했다.

핵심 판단은 다음과 같았다.

- 지금 당장 전체를 agent로 만들 필요는 없다
- 하지만 LangGraph로 옮기기 좋은 상태 기반 워크플로는 이미 존재한다
- 따라서 전면 교체보다 `orchestration layer만 추가`하는 방식이 가장 안전하다

---

## 3. 이번 단계의 목표

이번 작업의 목표는 아래 네 가지였다.

1. 의존성 정의를 현재 프로젝트 현실에 맞게 정리한다
2. `LangGraph`를 위한 최소 패키지 구조를 만든다
3. `/process` 플로우를 graph로 표현할 수 있는 뼈대를 만든다
4. 아직 실제 runtime endpoint 동작은 바꾸지 않는다

즉, 이번 단계는 "작동 중인 서비스를 바로 뜯어고치는 것"이 아니라, "새 구조를 병렬로 세팅해두는 것"에 집중했다.

---

## 4. 왜 이렇게 시작했는가

### 4.1 큰 리팩터링에서 가장 위험한 방식

가장 위험한 방식은 다음과 같다.

- endpoint 로직을 한 번에 LangGraph로 전환
- 서비스 계층과 라우팅 계층을 동시에 수정
- 의존성도 같이 바꾸고 예외 처리도 한 번에 바꾸는 것

이 방식은 실패했을 때 원인을 분리하기 어렵다.

### 4.2 이번에 택한 방식

이번에는 반대로, 변경을 단계적으로 쪼갰다.

1. 메타데이터와 의존성을 정리
2. graph 패키지 생성
3. state와 node wrapper 작성
4. graph skeleton 작성
5. compile 수준 검증
6. 다음 단계에서 endpoint 연결

이 접근의 장점은 다음과 같다.

- 기존 기능을 깨뜨리지 않는다
- 리뷰와 테스트 범위를 작게 유지할 수 있다
- 각 단계의 책임이 분명하다
- 문제가 생겨도 어디서 생겼는지 추적하기 쉽다

면접 관점에서도 이 순서는 설명력이 좋다. "구조를 바꾸되 서비스 안정성을 해치지 않는 방식으로 접근했다"는 메시지가 분명해진다.

---

## 5. 실제로 변경한 내용

이번 단계에서 실제로 추가하거나 수정한 것은 아래와 같다.

- `pyproject.toml`
- `requirements.txt`
- `app/graphs/__init__.py`
- `app/graphs/state.py`
- `app/graphs/errors.py`
- `app/graphs/routing.py`
- `app/graphs/nodes.py`
- `app/graphs/voice_process_graph.py`

아직 변경하지 않은 것은 아래다.

- `app/api/v1/endpoints/voice_translation.py`
- `app/services/*.py`의 기존 실행 흐름
- FastAPI 런타임 라우팅

즉, 현재 서비스는 그대로 두고, LangGraph 구조를 "옆에 새로 세운 상태"다.

---

## 6. 의존성 정리

### 6.1 문제 인식

처음 확인했을 때 `pyproject.toml`은 현재 프로젝트 상태와 맞지 않는 메타데이터를 가지고 있었다.

- 프로젝트 이름이 `slack-bot`으로 남아 있었음
- 실제 코드에서 쓰는 라이브러리들이 반영되지 않았음
- 반대로 현재 서버와 무관한 항목이 남아 있었음

이 상태로 LangGraph를 올리면 나중에 패키지 관리 기준이 흔들린다.

### 6.2 조치

그래서 `pyproject.toml`을 현재 음성 통역 서버 기준으로 정리했다.

반영한 주요 의존성:

- `fastapi`
- `uvicorn`
- `python-dotenv`
- `openai`
- `requests`
- `pydub`
- `python-jose`
- `python-multipart`
- `faster-whisper`
- `langgraph`

그리고 `requirements.txt`에도 `langgraph`를 추가했다.

### 6.3 왜 둘 다 손봤는가

이 저장소는 현재 `dockerfile` 기준으로는 `requirements.txt`를 사용하고 있고, 동시에 `pyproject.toml`도 존재한다.

즉, 실행 경로와 메타데이터 경로가 혼재되어 있다.

이 상황에서는 최소한 다음이 필요하다.

- 런타임 설치 파일에 `langgraph` 추가
- 프로젝트 메타데이터도 실제 코드 기준으로 정리

이번 단계에서는 둘을 모두 맞춰놓아서, 이후 어느 쪽 기준으로 정리하더라도 출발점이 맞게 했다.

---

## 7. `app/graphs` 패키지 추가

이번 단계의 핵심은 `LangGraph` 관련 코드를 기존 서비스 계층과 분리된 새 패키지로 만든 것이다.

추가한 구조는 다음과 같다.

```text
app/graphs/
  __init__.py
  state.py
  errors.py
  routing.py
  nodes.py
  voice_process_graph.py
```

이 구조는 "상태", "분기", "노드", "그래프 조립"을 분리하기 위한 최소 단위다.

---

## 8. `state.py`에서 한 일

### 8.1 역할

`state.py`는 graph 전체가 공유하는 상태 타입을 정의하는 파일이다.

이번에 `VoiceWorkflowState`를 추가했다.

여기에는 다음 종류의 값이 들어간다.

- 요청 메타데이터
- 사용자 정보
- 입력 텍스트 및 target language
- domain, glossary
- 파일 경로 정보
- STT/번역/TTS 결과
- voice 관련 상태
- 분기 플래그
- 에러 상태
- 로그 및 메트릭 정보

### 8.2 왜 중요한가

LangGraph에서 가장 중요한 것은 node보다 state다. node는 결국 state를 읽고 수정하는 함수이기 때문이다.

기존 endpoint 코드에서는 이런 값들이 로컬 변수로 흩어져 있었다.

- `source_text`
- `translated_text`
- `back_translated_text`
- `voice_id`
- `temp_path`
- `wav_path`

이걸 명시적인 state로 정리해두면 다음 장점이 생긴다.

- 어떤 데이터가 단계 사이를 오가는지 명확해진다
- 분기 기준을 state flag로 통일할 수 있다
- 테스트할 때 입력 상태와 출력 상태를 비교하기 쉬워진다
- 나중에 checkpoint나 tracing을 붙이기 쉬워진다

### 8.3 설계 포인트

이번 state는 아직 최소 공통형이다. 너무 많은 복잡한 객체를 넣지 않았다.

특히 아래 원칙을 지켰다.

- 외부 API client는 state에 넣지 않음
- 파일 핸들은 넣지 않음
- 직렬화하기 어려운 객체를 최대한 피함
- 그래프 분기에 필요한 값 위주로 구성

---

## 9. `errors.py`에서 한 일

### 9.1 역할

`errors.py`는 service 계층의 예외를 graph 레벨의 오류 상태로 바꾸기 위한 파일이다.

이번에 추가한 구조:

- `WorkflowError`
- `InputValidationError`
- `AudioConversionError`
- `STTWorkflowError`
- `TranslationWorkflowError`
- `VoiceLimitWorkflowError`
- `TTSWorkflowError`
- `map_exception_to_workflow_error`
- `build_error_state`

### 9.2 왜 필요했는가

기존 코드는 endpoint 내부에서 `HTTPException`과 service 예외 처리가 섞여 있었다. 이 구조는 FastAPI에는 맞지만, graph로 옮기면 관심사가 섞인다.

그래프에서는 보통 이렇게 나누는 편이 좋다.

- service: 외부 API나 저장소 관련 예외를 던짐
- graph: 그 예외를 workflow 의미로 변환
- endpoint: 최종적으로 HTTP status code로 변환

이번 단계에서는 그 중간 계층인 `workflow error` 개념을 먼저 만든 것이다.

### 9.3 면접에서 설명할 포인트

이 부분은 "예외를 단순히 try/except로 감싸는 수준이 아니라, 각 레이어가 이해하는 오류 의미를 분리했다"는 점을 강조할 수 있다.

즉:

- infra/service error
- workflow error
- HTTP error

이 세 레이어를 분리하려는 출발점이 이번 작업이다.

---

## 10. `routing.py`에서 한 일

### 10.1 역할

`routing.py`는 graph의 조건 분기 함수만 따로 모은 파일이다.

추가한 함수:

- `route_after_audio_detection`
- `route_after_translation`
- `route_after_voice_lookup`
- `route_after_tts`

### 10.2 왜 따로 뺐는가

분기 로직을 graph 정의 파일 안에 모두 넣으면, 그래프가 커질수록 읽기 어려워진다.

그래서 이번에는 다음 원칙을 적용했다.

- node는 "일"을 한다
- routing은 "어디로 갈지 결정"한다

이렇게 나누면 graph 파일은 구조를 보기 쉬워지고, routing은 독립적으로 테스트할 수 있다.

### 10.3 실제 의미

예를 들면,

- 파일이 `.webm`이면 변환 노드로 간다
- back translation이 켜져 있으면 역번역 노드로 간다
- 기존 `voice_id`가 없으면 clone 노드로 간다
- TTS에서 stale voice가 감지되면 recreate로 간다

이런 판단이 모두 state flag 기반으로 정리된다.

---

## 11. `nodes.py`에서 한 일

### 11.1 역할

`nodes.py`는 실제 graph 노드 함수들을 모아둔 파일이다.

추가한 노드는 다음과 같다.

- `initialize_process_request`
- `detect_audio_format`
- `convert_audio_if_needed`
- `transcribe_audio`
- `translate_text`
- `back_translate_text`
- `resolve_voice_id`
- `clone_voice`
- `synthesize_speech`
- `recreate_voice`
- `finalize_response_metadata`
- `cleanup_temp_files`

### 11.2 설계 원칙

각 노드는 가능하면 "한 가지 일만 한다"는 원칙으로 쪼갰다.

예를 들면:

- 오디오 형식 판별
- 오디오 변환
- STT
- 번역
- voice 조회
- voice 생성
- TTS

이렇게 역할을 나누면 장점이 많다.

- 특정 단계만 단위 테스트 가능
- 어떤 단계가 느린지 파악 쉬움
- 장애 위치 추적 쉬움
- 향후 fallback 추가하기 쉬움

### 11.3 중요한 설계 판단

이번 단계에서는 기존 서비스 함수를 그대로 재사용하는 wrapper 형태로 node를 만들었다.

즉, node가 직접 OpenAI나 ElevenLabs 호출을 새로 구현한 것이 아니라 아래를 재사용한다.

- `audio_service.convert_webm_to_wav`
- `stt_service.transcribe_audio`
- `translation_service.translate_text`
- `translation_service.back_translate_text_to_korean`
- `voice_service.get_voice_id_for_user`
- `voice_service.get_or_create_voice_id`
- `voice_service.recreate_voice_id`
- `voice_service.stream_speech`

이건 중요한 판단이다. 왜냐하면 리팩터링 초기에는 "기존 동작을 유지"하는 것이 우선이기 때문이다.

### 11.4 stale voice 처리

이 프로젝트에서 가장 중요한 예외 복구 로직 중 하나는 stale `voice_id`다.

이번 graph node 설계에서는 이걸 다음처럼 모델링했다.

1. `synthesize_speech` 실행
2. `VoiceNotFoundError` 발생 시 실패로 끝내지 않음
3. `stale_voice_detected=True` 상태를 반환
4. routing이 `recreate_voice`로 이동
5. 이후 다시 `synthesize_speech`

이 구조가 중요한 이유는, 기존 endpoint의 중첩된 `try/except`를 `상태 기반 분기`로 바꿀 수 있기 때문이다.

면접에서 이 부분은 "실패를 예외 처리로만 보지 않고, 복구 가능한 상태 전이로 설계했다"라고 설명하기 좋다.

### 11.5 cleanup 노드

임시 파일 정리는 workflow 끝에서 항상 필요한 작업이다.

이번에는 `cleanup_temp_files`를 별도 노드로 분리했다.

이것도 중요한 이유가 있다.

- 비즈니스 로직과 정리 로직 분리
- 후속 단계에서 finally-like 처리 전략 설계 가능
- 추후 실패 경로에서도 cleanup을 보장하는 구조로 확장 가능

현재 단계에서는 기본 노드만 만들었고, 이후 실제 endpoint 연결 시 실패 시 cleanup 보장 방식은 한 번 더 다듬을 계획이다.

---

## 12. `voice_process_graph.py`에서 한 일

### 12.1 역할

이 파일은 `/process` 플로우를 LangGraph `StateGraph`로 조립하는 파일이다.

즉, node를 실제 순서와 분기로 연결하는 레이어다.

### 12.2 왜 `/process`부터 시작했는가

세 개의 주요 API 중에서 `/process`가 가장 복잡하다.

이유:

- 파일 처리 포함
- STT 포함
- 번역 포함
- voice clone 포함
- TTS 포함
- stale voice 복구 포함

즉, 가장 복잡한 흐름을 먼저 graph로 표현할 수 있으면 나머지는 더 쉽게 따라온다.

### 12.3 현재 만든 graph 구조

현재 만든 흐름은 개념적으로 다음과 같다.

1. 초기화
2. 오디오 포맷 확인
3. 필요 시 변환
4. STT
5. 번역
6. 선택적 역번역
7. `voice_id` 조회
8. 없으면 clone
9. TTS
10. stale voice면 recreate
11. 응답 메타데이터 정리
12. 임시 파일 cleanup

### 12.4 왜 skeleton만 만들었는가

이번 단계에서는 graph를 실제 endpoint에 연결하지 않았다.

그 이유는 명확하다.

- 먼저 구조가 문법적으로 안전한지 확인
- graph abstraction이 현재 service와 잘 맞는지 확인
- endpoint 동작 변경 없이 준비 단계 완료

즉, 이번 graph는 "실전 연결 전 사전 골조"다.

---

## 13. 런타임 동작은 왜 아직 안 바꿨는가

이건 이번 단계에서 일부러 그렇게 했다.

아직 `voice_translation.py`를 graph invocation 기반으로 바꾸지 않은 이유는 다음과 같다.

- 구조 추가와 런타임 변경을 분리하기 위해
- 문제 발생 시 원인 범위를 좁히기 위해
- 기존 동작을 유지한 상태에서 scaffold를 검증하기 위해

이 접근은 포트폴리오에서 "무중단 리팩터링 전략"으로 설명하기 좋다.

즉, 단번에 바꾸는 대신 아래처럼 했다.

1. 새 구조 생성
2. 문법 검증
3. 다음 단계에서 한 endpoint씩 전환

---

## 14. 검증 과정

### 14.1 무엇을 검증했는가

이번 단계에서는 우선 문법 수준 검증을 수행했다.

실행한 검증:

```bash
PYTHONPYCACHEPREFIX=/tmp/pycache python3 -m compileall app
```

### 14.2 왜 이렇게 검증했는가

처음에는 일반적인 `python -m compileall app`을 시도했지만, 이 환경에서는 `python` 명령이 없었다.

그다음 `python3 -m compileall app`을 실행했는데, macOS python cache 디렉터리 권한 문제로 실패했다.

그래서 `PYTHONPYCACHEPREFIX=/tmp/pycache`를 지정해 pycache 위치를 작업 가능한 디렉터리로 바꿔 검증했다.

이 과정은 단순한 해프닝 같지만, 실제로는 실무적이다.

- 환경 제약을 확인했다
- 실패 원인을 추적했다
- 우회가 아니라 정상적인 대체 경로를 찾았다

면접에서는 이런 부분도 엔지니어링 태도로 설명할 수 있다.

---

## 15. 이번 단계에서 일부러 하지 않은 것

이번 단계에서 일부러 미뤄둔 것도 분명히 있다.

### 15.1 endpoint 연결 미실시

아직 `/process` endpoint는 graph를 호출하지 않는다.

### 15.2 공통 HTTP 변환기 미구현

graph 결과를 `HTTPException` 또는 `Response`로 변환하는 전용 adapter는 다음 단계에서 만들 예정이다.

### 15.3 실패 경로 cleanup 보장 강화 미완료

현재 cleanup 노드는 만들었지만, graph 실패 시에도 항상 cleanup이 보장되도록 하는 구조는 endpoint 연결 시점에 다시 정리할 계획이다.

### 15.4 테스트 코드 추가 미실시

이번 단계는 scaffold 중심이었기 때문에 테스트 코드까지는 아직 넣지 않았다.

이건 다음 단계에서 graph 연결과 함께 들어가야 한다.

---

## 16. 이번 작업의 기술적 의미

이번 단계는 기능을 추가한 것처럼 보일 수 있지만, 실제 의미는 더 구조적이다.

### 16.1 순차 로직을 상태 전이 구조로 옮길 준비

기존에는 endpoint 내부에서 변수와 예외 처리로 관리하던 흐름을, 앞으로는 `state + node + routing` 구조로 다룰 수 있게 했다.

### 16.2 서비스 계층 재사용

기존 외부 API 연동 코드를 버리지 않고 재사용 가능하게 설계했다.

즉, "새 프레임워크 도입 = 기존 코드 폐기"가 아니라, "orchestration 방식만 교체"하는 방향을 택했다.

### 16.3 장애 복구 패턴을 그래프 분기로 표현

특히 stale `voice_id` 같은 복구 흐름은 LangGraph로 옮겼을 때 더 명료해진다.

이건 단순한 코드 스타일 차이가 아니라, 운영성 차이다.

---

## 17. 포트폴리오에서 어떻게 설명할 수 있는가

### 17.1 짧은 설명 버전

기존 FastAPI 기반 음성 통역 서버에 LangGraph를 도입하기 위해, 먼저 런타임을 깨지 않는 범위에서 workflow state, node, routing 계층을 분리하고 `/process` 플로우의 graph skeleton을 만들었다.

### 17.2 조금 더 기술적인 설명 버전

기존 endpoint 중심의 순차 로직을 상태 기반 workflow로 점진 전환하기 위해, 서비스 계층은 유지한 채 orchestration 계층만 별도 `app/graphs` 패키지로 분리했다. 이 과정에서 workflow state 타입, 예외 매핑 계층, 조건 분기 함수, `/process`용 graph node wrapper와 graph builder를 추가했고, 런타임 변경 없이 compile 단계 검증까지 수행했다.

### 17.3 면접에서 강조할 수 있는 포인트

- 한 번에 다 바꾸지 않고 안전한 단계로 쪼개서 진행했다
- 기존 service 계층을 유지해서 리스크를 낮췄다
- 상태 기반 분기 구조로 확장성을 확보했다
- 복구 가능한 예외를 graph 분기로 재해석했다
- 환경 제약 하에서도 검증 가능한 방식을 찾았다

---

## 18. 다음 단계 계획

다음 단계의 목표는 명확하다.

1. `/process` endpoint를 graph invocation 기반으로 연결
2. graph 결과를 HTTP 응답으로 변환하는 adapter 작성
3. 실패 경로에서도 cleanup이 보장되도록 구조 보강
4. 최소한의 graph 단위 테스트 추가

즉, 이번 단계가 "토대"였다면 다음 단계는 "첫 실제 연결"이 된다.

---

## 19. 한 줄 회고

이번 작업은 LangGraph를 바로 서비스에 덮어씌운 것이 아니라, 기존 음성 통역 파이프라인을 안전하게 상태 기반 워크플로로 전환하기 위한 설계형 첫 단계였다.

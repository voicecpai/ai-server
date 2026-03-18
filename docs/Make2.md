# LangGraph 도입 2단계 작업 기록

## 1. 문서 목적

이 문서는 LangGraph 도입 1단계 이후 진행한 두 번째 작업을 정리한 기록이다.

1단계가 `구조를 세우는 단계`였다면, 2단계는 `실제 런타임 경로를 부분적으로 전환하는 단계`다.

이번 단계의 핵심은 다음 두 가지다.

1. `/process` endpoint를 실제로 LangGraph workflow에 연결
2. 이 연결 지점이 최소한의 테스트 가능 구조가 되도록 정리

즉, 이번 단계는 "설계 문서와 스캐폴딩"에서 끝나는 것이 아니라, 실제 동작 경로 하나를 새 구조로 옮긴 첫 번째 실전 전환이다.

---

## 2. 이번 단계의 목표

이번 단계에서 세운 목표는 명확했다.

1. 기존 `/process` 순차 로직을 graph invocation 기반으로 교체한다
2. endpoint는 입력 저장과 HTTP 응답 변환에 집중하게 만든다
3. graph 실행 실패를 workflow error 상태로 받아 HTTP status로 변환한다
4. cleanup은 graph 내부와 endpoint 외부에서 모두 안전하게 보장한다
5. 테스트는 `langgraph` 설치 여부와 무관하게 최소한 endpoint 레벨에서 작성 가능하게 만든다

---

## 3. 왜 `/process`부터 옮겼는가

세 가지 주요 엔드포인트 중 `/process`가 가장 복잡하다.

이유는 다음과 같다.

- 파일 업로드를 받음
- 오디오 포맷 처리 포함
- STT 포함
- 번역 포함
- voice 생성/재사용 포함
- TTS 포함
- stale `voice_id` 복구 포함

즉, 가장 복잡한 흐름을 옮기면 나머지 `/text`, `/text/translate`는 상대적으로 쉽게 패턴화할 수 있다.

---

## 4. 실제 변경한 내용

이번 단계에서 수정하거나 추가한 파일은 아래와 같다.

- `app/api/v1/endpoints/voice_translation.py`
- `app/graphs/runner.py`
- `app/graphs/errors.py`
- `app/graphs/__init__.py`
- `tests/test_voice_process_endpoint.py`

그리고 문서화용으로 이 파일 `Make2.md`를 추가했다.

---

## 5. `/process` endpoint 전환

### 5.1 이전 구조

기존 `/process` endpoint 안에는 거의 모든 로직이 직접 들어 있었다.

- 임시 파일 저장
- WebM -> WAV 변환
- STT
- 번역
- back translation
- voice 생성
- TTS
- stale voice 복구
- 응답 헤더 생성
- 임시 파일 삭제

즉, endpoint 함수가 너무 많은 책임을 가지고 있었다.

### 5.2 이번에 바꾼 구조

이번 단계에서는 `/process` endpoint의 역할을 아래로 줄였다.

1. 입력 파싱
2. glossary JSON 파싱
3. 업로드 파일 임시 저장
4. graph 초기 상태 생성
5. `run_voice_process_workflow(...)` 호출
6. graph 결과를 HTTP 응답으로 변환
7. 최종 cleanup 보장

이렇게 되면서 endpoint는 "HTTP boundary" 역할로 더 가까워졌다.

### 5.3 설계상의 의미

이건 단순한 코드 이동이 아니다.

핵심은 `비즈니스 흐름`과 `HTTP 입출력`을 분리하기 시작했다는 점이다.

즉:

- endpoint는 transport layer
- graph는 orchestration layer
- service는 external integration layer

이 세 레이어를 분리하는 첫 실전 적용이 이번 단계다.

---

## 6. `runner.py`를 왜 만들었는가

### 6.1 역할

`runner.py`는 graph 실행을 한 곳에서 감싸는 어댑터 역할을 한다.

여기서 하는 일은 다음과 같다.

- graph lazily loading
- graph invoke 실행
- 예외 발생 시 workflow error state 생성
- 실행 종료 후 cleanup 보조

### 6.2 왜 endpoint에서 바로 `graph.invoke(...)` 하지 않았는가

그렇게 하면 endpoint가 다시 graph 내부 예외와 cleanup에 대해 알아야 한다.

이번에는 책임을 분리하기 위해 아래처럼 나눴다.

- endpoint: 요청/응답
- runner: graph 실행 및 실패 상태화
- graph: 실제 workflow

이 구조는 나중에 graph가 더 많아질 때도 재사용 가능하다.

### 6.3 lazy import를 한 이유

이 단계에서 중요한 실무 이슈가 하나 있었다.

현재 개발 환경에는 아직 `langgraph` 패키지가 실제 설치되어 있지 않았다.

만약 `runner.py`나 `app.graphs.__init__`가 import 시점에 바로 `langgraph`에 의존하면 다음 문제가 생긴다.

- 앱 import 자체가 깨질 수 있음
- 테스트가 어려워짐
- endpoint mocking 테스트가 불가능해짐

그래서 이번에는 graph 객체 생성을 lazy하게 바꿨다.

즉:

- import 시점에는 `langgraph`를 바로 강제하지 않음
- 실제 workflow 실행 시점에만 graph를 생성

이것 덕분에 endpoint 레벨 테스트를 mock 기반으로 먼저 만들 수 있게 됐다.

이 결정은 면접에서 충분히 강조할 만한 포인트다. "환경 제약 때문에 테스트가 막히는 상황에서 import 구조를 조정해 테스트 가능성을 확보했다"는 설명이 가능하다.

---

## 7. 에러 변환 구조 보강

### 7.1 문제

graph는 실패 시 내부적으로 `error_code`, `error_message`를 상태에 담아 반환하도록 설계하고 있다.

하지만 endpoint는 결국 HTTP status code가 필요하다.

### 7.2 조치

그래서 `app/graphs/errors.py`에 `get_status_code_for_error_code(...)`를 추가했다.

이 함수는 다음 역할을 한다.

- `INPUT_VALIDATION_ERROR` -> `400`
- `VOICE_LIMIT_REACHED` -> `409`
- `STT_ERROR`, `TRANSLATION_ERROR`, `TTS_ERROR` -> `502`
- 그 외 -> `500`

### 7.3 의미

이건 작은 함수처럼 보이지만, 레이어 분리 관점에서는 중요하다.

- graph는 workflow 의미를 알고
- endpoint는 HTTP 의미를 안다

그 사이를 연결하는 변환 규칙을 명시적으로 만든 것이다.

---

## 8. cleanup 전략

### 8.1 왜 신경 썼는가

이 프로젝트는 업로드된 파일과 변환된 WAV 파일을 임시로 저장한다.

이런 시스템에서는 cleanup이 단순 부가 기능이 아니다. 운영 안정성과 직결된다.

### 8.2 이번 단계의 판단

cleanup은 두 층에서 보장하도록 했다.

1. graph 내부 `cleanup_temp_files` 노드
2. endpoint 최종 `finally` 성격의 `_cleanup_process_files(...)`

### 8.3 왜 중복을 허용했는가

중복 cleanup은 겉보기에는 비효율처럼 보일 수 있지만, 여기서는 오히려 안전장치다.

이유:

- graph 정상 종료 시 내부 cleanup 수행
- 중간 실패 시 endpoint가 한 번 더 정리
- 이미 삭제된 파일을 다시 지우려 해도 문제 없음

즉, 이중화된 cleanup은 비용보다 안정성이 더 중요하다고 판단했다.

---

## 9. 테스트 작성 전략

### 9.1 테스트 프레임워크 선택

현재 환경에는 `pytest`가 설치되어 있지 않았고, `langgraph`도 설치되어 있지 않았다.

그래서 이번 단계에서는 다음 기준으로 테스트를 설계했다.

- 표준 라이브러리 `unittest` 사용
- FastAPI `TestClient` 사용
- graph 자체는 mock 처리
- endpoint 통합 수준에서 `/process` 연결부를 검증

### 9.2 왜 이 전략이 맞았는가

지금 시점에서 중요한 것은 "LangGraph 구현 디테일 전체"보다, `/process` endpoint가 새 실행 구조를 제대로 감싸고 있는지 확인하는 것이다.

즉, 다음을 검증하는 편이 더 실용적이었다.

- endpoint가 workflow 결과를 Response로 잘 바꾸는가
- workflow 실패를 올바른 HTTP 에러로 바꾸는가
- invalid glossary 입력을 여전히 막는가
- 임시 파일 cleanup이 endpoint 레벨에서 수행되는가

---

## 10. 작성한 테스트 파일

추가한 테스트 파일:

- `tests/test_voice_process_endpoint.py`

### 10.1 테스트 1: 성공 경로

이 테스트는 아래를 검증한다.

- `/process` 호출 시 workflow 결과를 그대로 응답으로 변환하는지
- `audio/mpeg` 응답이 나가는지
- `X-Voice-ID` 같은 헤더가 내려가는지
- 요청 처리 후 임시 파일이 남지 않는지

여기서는 `run_voice_process_workflow`를 mock 처리하고, 고정된 `uuid`를 써서 temp 파일 경로를 예측 가능하게 만들었다.

### 10.2 테스트 2: 실패 경로

이 테스트는 workflow가 `TRANSLATION_ERROR`를 반환했을 때 endpoint가 HTTP `502`로 변환하는지 검증한다.

즉, graph 결과와 HTTP 계층의 연결 규칙이 맞는지 보는 테스트다.

### 10.3 테스트 3: 입력 검증 경로

이 테스트는 `glossary_json`이 잘못된 경우 `400`을 반환하는지 확인한다.

이건 기존 endpoint 입력 검증이 graph 전환 이후에도 그대로 유지되는지 보는 회귀 방지 테스트다.

---

## 11. 이번 단계의 기술적 의미

이번 단계는 단순히 endpoint 하나를 고친 게 아니다.

### 11.1 첫 실제 전환

1단계에서는 scaffold만 만들었다면, 이번에는 실제 서비스 경로 하나를 새 구조로 옮겼다.

즉, 아키텍처 논의에서 실행 가능한 코드로 넘어온 첫 지점이다.

### 11.2 테스트 가능성 확보

환경에 `langgraph`가 설치되지 않은 상황에서도, import 구조를 개선해서 endpoint 레벨 테스트를 쓸 수 있게 했다.

이건 실무적으로 중요하다.

- 모든 의존성이 준비되기 전에도 일부 회귀 테스트 가능
- 구조 변경에 대한 최소한의 안전망 확보

### 11.3 점진적 전환 전략 유지

이번에도 여전히 "한 번에 다 바꾸지 않는 전략"을 유지했다.

- `/process`만 전환
- `/text`, `/text/translate`는 아직 기존 구조 유지
- 테스트도 가장 중요한 연결부부터 추가

이 방식은 기술적으로도, 협업 관점에서도 설득력이 있다.

---

## 12. 포트폴리오 / 면접용 설명 포인트

### 12.1 짧은 설명

LangGraph 도입 2단계에서는 가장 복잡한 `/process` 음성 처리 endpoint를 실제 workflow runner 기반으로 전환하고, 실패 상태를 HTTP 응답으로 변환하는 어댑터 계층과 endpoint 레벨 회귀 테스트를 추가했다.

### 12.2 더 기술적인 설명

기존 FastAPI endpoint에 섞여 있던 순차 처리 로직을 LangGraph orchestration 계층으로 이동시키기 위해, `/process`를 graph runner 호출 방식으로 리팩터링했다. 이 과정에서 workflow error -> HTTP status 매핑, lazy graph loading, 이중 cleanup 보장, mock 기반 endpoint 테스트를 함께 도입해 안정적인 점진 전환 구조를 만들었다.

### 12.3 면접에서 강조할 수 있는 포인트

- 가장 복잡한 흐름부터 부분 전환했다
- 환경 제약을 고려해 lazy import 구조를 선택했다
- graph 실패를 workflow state로 받고 HTTP로 변환하는 adapter를 만들었다
- cleanup을 이중 보장해 운영 안정성을 높였다
- mock 기반 회귀 테스트를 먼저 도입해 안전하게 전환했다

---

## 13. 남아 있는 한계

이번 단계에도 아직 남은 과제가 있다.

- `langgraph` 실제 설치 후 graph 자체 실행 테스트 필요
- `/text`, `/text/translate` 전환 미완료
- graph 단위 테스트 미작성
- endpoint와 runner 사이의 공통 response adapter 일반화 가능

즉, 이번 단계는 "완성"이 아니라 "첫 번째 실제 연결 + 테스트 기반 마련"이라고 보는 것이 정확하다.

---

## 14. 다음 단계 제안

다음 단계로는 아래 순서가 가장 좋다.

1. `langgraph` 실제 설치
2. graph 실행 자체를 검증하는 테스트 추가
3. `/text/translate`를 같은 패턴으로 전환
4. 이후 `/text` 전환

즉, 이번 단계 다음의 핵심은 "mock 기반 endpoint 테스트"에서 "실제 graph 실행 테스트"로 넘어가는 것이다.

---

## 15. 한 줄 회고

이번 작업은 LangGraph 구조를 단순히 추가하는 수준을 넘어서, 실제 `/process` 요청 경로를 새 orchestration 구조로 연결하고, 그 연결이 테스트 가능하도록 import 구조와 에러/cleanup 전략까지 함께 정리한 단계였다.

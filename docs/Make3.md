# LangGraph 도입 3단계 작업 기록

## 1. 문서 목적

이 문서는 LangGraph 도입 3단계 작업을 정리한 기록이다.

1단계에서 LangGraph 기반 구조를 위한 scaffold를 만들었고,  
2단계에서 `/process` endpoint를 실제 LangGraph workflow로 연결했다.  
이번 3단계에서는 `/text/translate` endpoint를 같은 방향으로 옮기되, 기존 endpoint가 가지고 있던 동작 특성을 그대로 유지하는 것을 목표로 했다.

특히 이번 단계의 핵심은 다음 두 가지다.

1. `/text/translate`의 번역 + TTS 흐름을 LangGraph orchestration으로 이동
2. stale `voice_id` 처리 정책은 `/process`와 다르게 유지

즉, 이번 단계는 단순 복제가 아니라, 엔드포인트별 정책 차이를 반영한 workflow 분리 작업이다.

---

## 2. 이번 단계의 목표

이번 작업의 목표는 아래와 같았다.

1. `/text/translate`를 endpoint 내부 순차 로직에서 graph runner 호출 방식으로 바꾼다
2. `/process`에서 만든 공통 graph 계층을 최대한 재사용한다
3. `/text/translate`의 기존 UX/에러 동작을 유지한다
4. endpoint 레벨 테스트를 추가해 회귀를 막는다

여기서 중요한 점은 "LangGraph로 옮긴다"가 목적이 아니라,  
"외부 계약은 유지한 채 내부 orchestration만 구조화한다"가 목적이라는 점이다.

---

## 3. 왜 `/text/translate`를 따로 분리했는가

겉보기에는 `/process`와 `/text/translate`가 비슷하다.

- 둘 다 번역을 한다
- 둘 다 back translation을 한다
- 둘 다 TTS를 한다
- 둘 다 최종적으로 오디오를 반환한다

하지만 중요한 차이가 있다.

### 3.1 `/process`

`/process`는 음성 샘플이 함께 들어오므로, stale `voice_id`가 발견되면 다시 voice를 재생성할 수 있다.

즉:

1. voice_id stale 감지
2. voice 재생성
3. TTS 재시도

가 가능하다.

### 3.2 `/text/translate`

`/text/translate`는 텍스트만 들어온다.  
즉, 새로운 voice clone을 만들 수 있는 음성 샘플이 없다.

따라서 stale `voice_id`가 발견되면 `/process`처럼 복구하면 안 된다.

기존 정책은 다음과 같았다.

1. stale `voice_id` 감지
2. 저장된 `voice_id` 삭제
3. `409` 반환
4. 사용자에게 `/process`로 다시 등록하라고 유도

이번 단계의 핵심은 바로 이 정책을 LangGraph 안으로 옮기되, 기존 동작을 바꾸지 않는 것이었다.

---

## 4. 실제로 변경한 파일

이번 단계에서 추가 또는 수정한 주요 파일은 다음과 같다.

- `app/graphs/text_translate_graph.py`
- `app/graphs/state.py`
- `app/graphs/errors.py`
- `app/graphs/routing.py`
- `app/graphs/nodes.py`
- `app/graphs/runner.py`
- `app/api/v1/endpoints/voice_translation.py`
- `tests/test_voice_process_endpoint.py`

즉, 이번 단계는 graph 정의, node, runner, endpoint, test까지 한 번에 이어지는 "실제 전환 단계"였다.

---

## 5. `state.py`에서 바꾼 것

이번 단계에서는 상태 객체에 `should_recreate_stale_voice` 플래그를 추가했다.

이 플래그의 의미는 간단하다.

- `True` 이면 stale voice를 재생성한다
- `False` 이면 stale voice를 지우고 실패로 종료한다

이 작은 플래그가 중요한 이유는, 같은 `synthesize_speech` 노드를 쓰더라도  
엔드포인트별 복구 정책을 다르게 할 수 있게 해주기 때문이다.

즉:

- `/process`는 `should_recreate_stale_voice=True`
- `/text/translate`는 `should_recreate_stale_voice=False`

이렇게 분리된다.

이 설계는 코드 중복을 줄이고, 정책 차이는 state로 제어한다는 점에서 LangGraph 구조에 잘 맞는다.

---

## 6. `errors.py`에서 바꾼 것

이번 단계에서는 `VoiceRegistrationRequiredError`를 새로 추가했다.

이 에러의 의미는 다음과 같다.

- 현재 저장된 voice_id로는 처리가 불가능하다
- 사용자가 다시 `/process`를 통해 voice 등록을 해야 한다

이 에러는 단순히 "TTS 실패"와 다르다.

- TTS 실패는 외부 서비스 실패일 수 있다
- Voice registration required는 사용자 상태가 재등록이 필요한 비즈니스 상태다

따라서 이 둘을 같은 에러로 다루면 안 된다.

이 에러 코드는 `VOICE_REGISTRATION_REQUIRED`로 매핑했고,  
HTTP에서는 `409`로 변환되도록 연결했다.

이렇게 함으로써 endpoint는 여전히 기존과 동일한 의미의 응답을 반환할 수 있다.

---

## 7. `routing.py`에서 바꾼 것

기존 `route_after_tts`는 stale voice가 감지되면 무조건 `recreate_voice`로 가는 구조였다.

하지만 이제는 그럴 수 없다. `/text/translate`는 stale voice가 나와도 재생성하면 안 되기 때문이다.

그래서 분기 로직을 다음처럼 확장했다.

1. stale voice가 아니면 `finalize_response_metadata`
2. stale voice이고 재생성 허용이면 `recreate_voice`
3. stale voice이고 재생성 비허용이면 `clear_stale_voice`

즉, 이번 단계의 핵심은 `stale voice 처리 정책을 routing에서 분기 가능하게 만들었다`는 점이다.

이것은 단순한 if문 수정이 아니라, recovery policy를 graph 레벨에서 선언적으로 표현한 것이다.

---

## 8. `nodes.py`에서 추가한 것

이번 단계에서는 `/text/translate`에 필요한 node를 추가했다.

### 8.1 `initialize_text_translate_request`

역할:

- `/text/translate`용 state 초기화
- 입력 텍스트와 target language 정규화
- 필수 입력 검증
- `source_text`를 `input_text`로 설정
- `should_recreate_stale_voice=False` 설정

이 node가 중요한 이유는 `/process`와 초기 상태 구성이 다르기 때문이다.

`/text/translate`는:

- 파일 경로가 없음
- 음성 샘플이 없음
- source text가 이미 존재함

그래서 별도 초기화 node가 필요했다.

### 8.2 `require_existing_voice_id`

역할:

- 사용자에게 저장된 `voice_id`가 반드시 있어야 하는 흐름에서 이를 강제
- 없으면 `VoiceRegistrationRequiredError` 발생

이 node는 `/process`의 `resolve_voice_id`와 다르다.

- `/process`는 voice가 없으면 clone으로 가도 됨
- `/text/translate`는 voice가 없으면 바로 실패해야 함

즉, 같은 "voice 조회"처럼 보이지만 정책이 달라서 별도 node가 필요했다.

### 8.3 `clear_stale_voice`

역할:

- stale voice 감지 시 저장된 `voice_id` 삭제
- workflow를 실패 상태로 마무리
- 사용자에게 `/process`로 재등록하라는 메시지를 남김

이 node는 이번 단계의 핵심이다.

이전에는 endpoint의 `except VoiceNotFoundError` 안에서 하던 일을,  
이제는 graph node가 수행한다.

이렇게 되면 stale voice 처리도 endpoint 예외 처리 코드가 아니라,  
명시적인 workflow 단계가 된다.

### 8.4 기존 node 재사용

이번 단계에서는 아래 node는 그대로 재사용했다.

- `translate_text`
- `back_translate_text`
- `synthesize_speech`
- `finalize_response_metadata`

이건 중요한 구조적 장점이다.

즉, 엔드포인트마다 graph를 새로 만들더라도  
실제 작업 단위는 재사용하고,  
순서와 분기만 바꾼다.

이것이 LangGraph를 도입하는 가장 큰 이유 중 하나다.

---

## 9. `text_translate_graph.py`를 만든 이유

이번 단계에서는 `/text/translate` 전용 graph 파일을 새로 추가했다.

이 graph는 다음 흐름을 정의한다.

1. 요청 초기화
2. 기존 voice_id 강제 조회
3. 번역
4. 선택적 back translation
5. TTS
6. stale voice면 clear_stale_voice
7. 정상 응답이면 finalize_response_metadata

이 graph가 중요한 이유는, `/process`와 흐름이 비슷해 보여도 정책이 다르다는 점을 코드 구조에서 명확히 드러내기 때문이다.

즉, graph를 분리함으로써 다음을 얻었다.

- 엔드포인트 정책 차이가 파일 단위로 드러남
- 공통 node는 재사용 가능
- endpoint는 더 얇아짐
- 테스트 경계가 명확해짐

---

## 10. `runner.py`에서 바꾼 것

이번 단계에서는 `run_text_translate_workflow(...)`를 추가했다.

이 함수의 역할은 다음과 같다.

- `/text/translate` graph 실행
- 실행 중 예외가 발생하면 workflow error state로 변환
- endpoint가 결과를 바로 읽을 수 있는 형태로 반환

즉, `/process`에 이어 `/text/translate`도 이제 "graph를 직접 invoke하는 구조"가 아니라,  
runner를 통해 실행하는 구조가 되었다.

이렇게 runner를 두는 이유는 다음과 같다.

- graph import를 lazy하게 유지할 수 있다
- 예외 -> 상태 변환을 한 곳에서 처리할 수 있다
- endpoint가 graph 내부 구현을 몰라도 된다

---

## 11. `voice_translation.py`에서 바꾼 것

이번 단계에서 `/text/translate` endpoint는 내부적으로 완전히 다른 구조가 되었다.

### 11.1 이전

endpoint 안에서 직접 수행하던 일:

- text 검증
- target_lang 검증
- voice_id 조회
- 번역
- back translation
- TTS
- stale voice 처리
- 응답 헤더 생성

### 11.2 이후

이제 endpoint가 하는 일:

1. payload에서 초기 state 구성
2. `run_text_translate_workflow(...)` 호출
3. 결과를 `_build_text_translate_http_response(...)`로 변환

즉, endpoint는 transport boundary에 더 가까워졌고,  
실제 비즈니스 흐름은 graph 계층으로 내려갔다.

또한 `_build_text_translate_http_response(...)`를 추가해서,  
graph 결과를 FastAPI 응답으로 바꾸는 역할도 분리했다.

이 구조는 `/process`와 형태가 맞춰지므로 유지보수성이 좋아진다.

---

## 12. 테스트에서 추가한 내용

이번 단계에서는 기존 테스트 파일에 `/text/translate`용 케이스를 추가했다.

추가한 테스트는 두 개다.

### 12.1 성공 경로 테스트

검증 내용:

- workflow 결과가 오디오 응답으로 정상 변환되는지
- 응답 헤더가 잘 내려가는지
- `run_text_translate_workflow`가 실제로 호출되는지

이 테스트는 endpoint와 workflow runner 사이의 연결이 정상인지 본다.

### 12.2 voice registration required 실패 테스트

검증 내용:

- workflow가 `VOICE_REGISTRATION_REQUIRED`를 반환하면
- endpoint가 이를 `409`로 변환하는지
- detail 메시지가 기존 UX와 동일한지

이 테스트가 중요한 이유는 이번 단계의 핵심 정책이 stale voice 처리 유지에 있기 때문이다.

즉, "LangGraph로 바꾸면서도 사용자 경험은 바뀌지 않았다"는 것을 검증하는 테스트다.

---

## 13. 검증 결과

이번 단계의 검증은 아래 기준으로 수행했다.

```bash
PYTHONPYCACHEPREFIX=/tmp/pycache python3 -m compileall app tests
PYTHONPYCACHEPREFIX=/tmp/pycache python3 -m unittest tests.test_voice_process_endpoint
```

결과:

- compile 통과
- 총 5개 테스트 통과

테스트 실행 중 환경 경고는 있었다.

- `urllib3`의 LibreSSL 경고
- `pydub`의 ffmpeg 경고

하지만 테스트 실패 원인은 아니었고, endpoint 연결 검증은 정상적으로 완료되었다.

---

## 14. 이번 단계의 기술적 의미

이번 작업은 단순히 endpoint 하나를 더 옮긴 것이 아니다.

### 14.1 정책 기반 orchestration 분리

이전까지는 "workflow를 graph로 옮긴다"가 중심이었다면,  
이번 단계에서는 "엔드포인트별 정책 차이를 graph state와 routing으로 표현한다"는 수준까지 갔다.

### 14.2 공통 작업과 정책 차이의 분리

이번 구조는 다음처럼 나뉜다.

- 공통 작업: 번역, back translation, TTS
- 정책 차이: stale voice 처리, voice 존재 강제 여부

이 분리가 되어야 LangGraph를 도입한 의미가 생긴다.

### 14.3 endpoint 의존 로직 축소

기존 endpoint의 `try/except` 중심 흐름을 graph 기반 상태 전이로 내렸기 때문에,  
이제 endpoint는 훨씬 얇고 예측 가능해졌다.

이 구조는 이후 `/text`를 옮길 때도 그대로 재사용할 수 있다.

---

## 15. 포트폴리오 / 면접용 설명 포인트

### 15.1 짧은 설명

LangGraph 도입 3단계에서는 `/text/translate` endpoint를 graph runner 기반 구조로 전환하고, `/process`와는 다른 stale voice 복구 정책을 state/routing 수준에서 분리해 기존 사용자 경험을 유지했다.

### 15.2 기술적인 설명

기존 `/text/translate` endpoint에 섞여 있던 voice 존재 검증, 번역, back translation, TTS, stale voice 정리 로직을 LangGraph orchestration 계층으로 옮겼다. 이 과정에서 `should_recreate_stale_voice` 같은 정책 플래그를 state에 추가하고, `clear_stale_voice` node와 `VOICE_REGISTRATION_REQUIRED` error를 도입해 엔드포인트별 복구 전략 차이를 graph 분기로 표현했다.

### 15.3 강조 포인트

- 비슷한 엔드포인트를 그대로 복붙하지 않고 정책 차이를 구조로 표현했다
- 공통 node는 재사용하고 분기 정책만 다르게 설계했다
- 외부 API 계약은 유지했다
- endpoint 레벨 회귀 테스트로 기존 UX를 보호했다

---

## 16. 남은 작업

현재 기준으로 다음 자연스러운 단계는 `/text` endpoint 전환이다.

남아 있는 과제:

1. `/text`를 LangGraph runner로 전환
2. 공통 response builder를 더 일반화할지 검토
3. graph 단위 테스트 추가
4. 실제 Python 3.12 환경 기준 검증 자동화

즉, 지금까지 `/process`, `/text/translate` 두 경로를 옮겼고,  
마지막으로 `/text`를 옮기면 1차 구조 전환이 거의 마무리된다.

---

## 17. 한 줄 회고

이번 작업은 `/text/translate`를 LangGraph로 옮기면서, 단순한 흐름 이전이 아니라 "엔드포인트별 복구 정책 차이까지 상태와 분기로 모델링한 단계"였다.

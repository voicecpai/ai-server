# 아키텍처 / 워크플로우 리뷰 메모

이 문서는 현재 코드베이스를 기준으로 받은 리뷰를 정리하고, 각 항목에 대해 얼마나 타당한지와 어떤 방향으로 반영하는 것이 좋은지 기록하기 위한 메모다.

핵심 원칙은 다음과 같다.

- 리뷰 포인트를 그대로 복붙하지 않고 현재 구현과의 일치 여부를 함께 본다.
- 실제 리스크가 큰 항목부터 우선순위를 둔다.
- 구조 개선은 `지금 코드와 잘 맞는 방식`으로 반영한다.

---

## 1. 전체 평가

전체적으로 좋은 리뷰다.

특히 아래 항목들은 현재 코드의 실제 구조와 잘 맞닿아 있다.

- `/text` endpoint만 LangGraph를 거치지 않는 비일관성
- `/process` endpoint의 과한 책임 집중
- stale voice 복구 루프의 무제한 가능성
- broad `except Exception` 사용 범위

반면 아래 항목들은 방향은 맞지만, 현재 코드 상태를 조금 더 정확하게 표현하는 편이 좋다.

- timeout 미반영
- 동시성 미고려
- logging 미고려

이 항목들은 "전혀 없음"보다는 "일부는 구현되어 있으나 보강 필요"가 더 정확하다.

---

## 2. Architecture

### 2.1 계층 분리

`Endpoint -> Runner -> LangGraph -> Node -> Service` 계층 분리는 현재 코드에서 비교적 명확하게 잡혀 있다.

좋은 점:

- endpoint가 graph 실행의 진입점 역할을 한다.
- runner가 graph invoke와 error state 변환을 담당한다.
- node가 workflow step 단위로 분리되어 있다.
- service가 외부 API 및 저장소 접근을 담당한다.

이 부분은 현재 구조의 장점으로 봐도 된다.

### 2.2 `/text` endpoint 일관성

이 지적은 타당하다.

현재 `/process`, `/text/translate`는 LangGraph를 통해 실행되지만 `/text`는 `voice_service`를 직접 호출한다. 따라서 voice 정책 변경, stale voice 처리 변경, 응답 메타데이터 정책 변경이 생기면 두 경로를 함께 수정해야 한다.

권장 방향:

- `/text`도 별도 graph 또는 공통 TTS workflow 진입점으로 흡수
- 최소한 stale voice 처리와 TTS 응답 생성 로직은 공통화

### 2.3 `/process` endpoint 책임 과다

이 지적도 타당하다.

현재 `/process` endpoint는 다음을 모두 수행한다.

- 업로드 파일 저장
- glossary 파싱
- request fingerprint 계산
- 캐시 조회
- workflow 초기 state 구성
- workflow 실행
- 응답 변환
- temp 파일 정리

endpoint가 HTTP adapter 역할을 넘어서 orchestration 상세까지 많이 알고 있다.

권장 방향:

- fingerprint 계산 + 캐시 hit/miss 판단을 별도 application service로 이동
- 파일 저장/정리도 upload helper 또는 request preparation 계층으로 분리
- endpoint는 입력 파싱, auth, response 변환 중심으로 축소

---

## 3. LangGraph

### 3.1 graph 두 개로 분리한 점

좋은 판단이다.

`/process`와 `/text/translate`는 공유 node가 많지만 정책 차이도 분명하다. 현재처럼 graph를 분리해 route 정책 차이를 명시적으로 표현한 것은 유지보수 측면에서 유리하다.

### 3.2 State 분리 제안

리뷰 방향은 좋다. 다만 적용 방식은 조심할 필요가 있다.

현재 `VoiceWorkflowState`는 단순 entity가 아니라 다음을 함께 담는 workflow contract다.

- 입력값
- 중간 산출물
- 분기 플래그
- 복구 신호
- 최종 응답 재료
- 실패 상태

그래서 runtime state 객체를 여러 개로 완전히 쪼개기보다는, 타입 정의를 관심사별로 나누고 최종 workflow state는 하나로 유지하는 편이 더 적합하다.

권장 방향:

- `InputState`
- `TranslationState`
- `VoiceState`
- `ResultState`

위와 같은 `TypedDict` 조각으로 나눈 뒤, 최종 `VoiceWorkflowState`가 이를 합치는 방식이 현실적이다.

이 접근의 장점:

- 각 node가 주로 어떤 필드군을 다루는지 빠르게 파악 가능
- 문서화와 온보딩 개선
- 기존 graph merge 방식과 partial update 스타일을 거의 유지 가능

### 3.3 Retry loop

현재 번역 품질 retry는 `retry_count < 1` 조건으로 최대 1회 재시도한다.

이건 무한 루프를 방지하는 가장 단순한 안전장치로는 충분하다. 다만 retry 정책이 node 내부 로직에 박혀 있어서, 추후 정책 변경 시 graph 레벨 제어와 분산될 수 있다.

권장 방향:

- 현재 수준에서는 큰 문제는 아님
- 장기적으로는 `max_translation_retry_count` 같은 state 필드나 설정값으로 외부화 가능
- 필요하면 LangGraph recursion limit도 방어선으로 추가

### 3.4 stale voice 복구 루프

이 항목은 우선순위가 높다.

현재 `/process` graph에는 아래 루프가 있다.

- `synthesize_speech`
- `recreate_voice`
- `synthesize_speech`

ElevenLabs 측 문제나 외부 상태 불안정이 지속되면 반복 탈출 조건이 없다.

권장 방향:

- stale voice recreate 횟수 state 추가
- 예: `stale_voice_retry_count`, `max_stale_voice_retry_count`
- 제한 초과 시 `VOICE_REGISTRATION_REQUIRED` 또는 별도 복구 실패 에러로 종료

### 3.5 라우팅 반환값 `"continue"`

동작 자체는 문제가 없지만 가독성은 떨어진다.

`route_after_quality_evaluation()`만 보면 다음 노드가 무엇인지 바로 드러나지 않고, conditional edge 매핑까지 같이 읽어야 한다.

권장 방향:

- `"continue"` 대신 실제 목적지를 드러내는 값 사용
- 예: `/process` 쪽은 `"resolve_voice_id"`, `/text/translate` 쪽은 `"synthesize_speech"`

단, 두 graph가 같은 routing 함수를 공유하고 있으므로 이 경우에는

- routing 함수를 graph별로 분리하거나
- 더 의미 있는 route token 이름을 쓰는 방식

중 하나를 선택하는 것이 좋다.

---

## 4. Code Quality / Reliability

### 4.1 broad exception catch

이 지적은 타당하다.

현재 service와 node 다수에서 `except Exception`을 사용한다. 이 패턴은 외부 API 실패와 프로그래밍 오류를 함께 감싸 버려 디버깅 신호를 약하게 만들 수 있다.

권장 방향:

- 외부 API 예외
- 파일 I/O 예외
- 입력 검증 예외
- 비즈니스 정책 예외

를 가능한 범위에서 구분

단, graph boundary나 endpoint boundary처럼 "마지막 보호막" 역할의 broad catch는 일부 유지 가능하다.

### 4.2 외부 API retry

이 항목은 의미 있다.

현재 OpenAI / ElevenLabs 호출에 대해 애플리케이션 레벨의 retry/backoff가 명시적으로 구현되어 있지 않다. 일시적 네트워크 오류나 rate limit에 대한 복원력이 높지는 않다.

권장 방향:

- idempotent하거나 재시도가 안전한 호출만 선별 적용
- translation/STT/TTS 각각 retry 가능 조건을 다르게 둠
- exponential backoff + jitter 검토

주의:

- voice cloning은 외부 자원 생성이므로 무조건적인 재시도는 조심해야 한다.

### 4.3 timeout

리뷰 취지는 맞지만 표현은 다듬는 것이 좋다.

현재 ElevenLabs 요청에는 이미 `requests.post(..., timeout=(10, 120))`, `timeout=(10, 300)` 형태의 timeout이 있다.

즉 "timeout이 전혀 없다"기보다는:

- ElevenLabs timeout은 있음
- OpenAI 호출 timeout은 명시적 설정이 약함
- graph 실행 시간 상한은 별도 제어가 없음

이렇게 표현하는 편이 정확하다.

### 4.4 동시성

이 항목도 부분적으로 맞다.

현재 voice clone/create 경로에는 `VOICE_DB_LOCK`이 있어, 같은 사용자의 voice 생성이 완전히 무방비 상태는 아니다.

하지만 여전히 아래 문제는 남아 있다.

- workflow 전체 단위 dedupe는 없음
- fingerprint 캐시 miss 후 같은 요청이 동시에 들어오면 중복 처리 가능
- 결과 저장 시점의 경쟁 조건 가능성

즉 "동시성 미고려"보다는 "부분 대응은 있으나 workflow 전체 보호는 부족"으로 보는 편이 적절하다.

### 4.5 결과 저장 경쟁 조건

타당한 지적이다.

현재 `/process` 결과 저장은 다음 순서로 수행된다.

- 오디오 파일 기록
- metadata JSON 기록
- fingerprint 캐시 DB 업데이트

중간 실패 시 불일치가 생길 수 있다.

권장 방향:

- metadata를 temp file에 쓴 뒤 atomic rename
- 가능하면 캐시 DB 기록과 파일 기록의 복구 전략 정의
- 손상된 엔트리 정리 로직은 이미 일부 있으므로 이를 더 명시화

### 4.6 logging

이 지적은 절반 정도 맞다.

현재 endpoint, runner, voice service, stt service에는 logging이 일부 있다. 따라서 "로깅이 거의 없다"는 표현은 조금 과하다.

하지만 다음은 개선 여지가 크다.

- node 시작/종료 로그 부족
- routing decision 로그 없음
- audio_service에서 `print()` 사용

권장 방향:

- `audio_service`의 `print()` 제거
- route 결정 로그 추가
- workflow 공통 correlation id인 `request_id`를 로그에 더 일관되게 포함

---

## 5. 우선순위 제안

### 5.1 바로 고치면 좋은 항목

- `/text` 흐름의 공통 workflow 편입 또는 최소 공통화
- stale voice 복구 루프 제한 추가
- broad `except Exception` 범위 축소
- `audio_service`의 `print()`를 logging으로 교체

### 5.2 다음 단계에서 개선할 항목

- state 타입을 관심사별 `TypedDict` 조합으로 리팩터링
- `/process` endpoint orchestration 로직 분리
- 결과 저장 원자성 개선
- routing token 명확화

### 5.3 중장기 검토 항목

- 외부 API retry / backoff 전략 수립
- graph 실행 상한 시간 관리
- workflow 단위 동시성 제어 및 dedupe 강화

---

## 6. 결론

이 리뷰는 전반적으로 품질이 좋고, 실제로 손대야 할 구조적 지점을 잘 짚었다.

다만 반영 방식은 현재 코드의 특성을 존중해야 한다.

특히 state 설계는 "여러 state 객체로 분해"보다 "관심사별 타입 분리 + 단일 workflow state 유지"가 더 적합하고, timeout/동시성/logging은 "부재"보다 "부분 구현 후 보강 필요"로 해석하는 편이 정확하다.

가장 먼저 다룰 가치가 큰 것은 다음 네 가지다.

- `/text` 일관성 개선
- stale voice 루프 제한
- broad exception 정리
- endpoint 책임 축소

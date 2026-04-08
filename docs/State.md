# VoiceWorkflowState 설계 상세 설명

## 1. 이 문서의 목적

이 문서는 `app/graphs/state.py`의 `VoiceWorkflowState`가 왜 현재 형태로 설계되어 있는지 아주 자세히 설명하기 위한 문서다.

핵심 질문은 단순하다.

1. 왜 별도의 `State`가 필요한가
2. 왜 `TypedDict(total=False)`를 썼는가
3. 왜 필드가 이렇게 나뉘어 있는가
4. 왜 어떤 값은 `Node` 로컬 변수로 두지 않고 `State`에 올렸는가
5. 왜 `/process`와 `/text/translate`가 같은 State 계약을 공유하는가
6. 현재 설계의 장점과 한계는 무엇인가

이 문서는 현재 코드 기준으로 작성한다. 즉, "이론적으로 좋은 State"가 아니라 지금 이 프로젝트가 실제로 어떻게 동작하는지에 맞춰 설명한다.

---

## 2. 한 줄 결론

`VoiceWorkflowState`는 단순한 데이터 묶음이 아니다.  
이 프로젝트에서는 `workflow의 입력`, `중간 산출물`, `분기 조건`, `복구 신호`, `최종 응답 재료`, `실패 상태`를 모두 공유하는 공통 계약이다.

즉, 이 State는 다음 세 층을 연결하는 접점이다.

- FastAPI endpoint가 graph에 넘기는 입력 계약
- LangGraph node들이 읽고 쓰는 실행 계약
- endpoint/result service가 최종 응답과 저장 payload를 만드는 출력 계약

그래서 State 설계는 "변수들을 어디에 둘까" 문제가 아니라, `시스템의 공통 언어를 어떻게 정의할까`의 문제다.

---

## 3. 왜 State가 필요한가

이 프로젝트의 핵심 흐름은 단순 함수 한두 개로 끝나지 않는다.

- 오디오 업로드
- 포맷 판별
- 필요 시 변환
- STT
- 번역
- 역번역
- voice 조회
- 없으면 clone
- stale voice면 재생성
- TTS
- 응답 헤더 구성
- 실패 시 에러 상태 반환

이 단계들은 서로 다른 종류의 데이터를 필요로 한다.

예를 들어:

- `detect_audio_format`은 파일 확장자와 임시 파일 경로가 필요하다.
- `transcribe_audio`는 실제 음성 샘플 경로가 필요하다.
- `translate_text`는 `source_text`, `target_lang`, `domain`, `glossary_terms`가 필요하다.
- `synthesize_speech`는 `translated_text`, `voice_id`가 필요하다.
- `route_after_tts`는 `stale_voice_detected`, `should_recreate_stale_voice`를 본다.

이걸 endpoint 지역변수와 함수 인자로만 계속 전달하면 몇 가지 문제가 생긴다.

1. 어떤 단계가 어떤 값을 읽고 쓰는지 구조적으로 드러나지 않는다.
2. 중간 단계가 늘수록 함수 시그니처가 비대해진다.
3. 분기 기준이 함수 밖으로 흩어져 추적이 어려워진다.
4. 실패를 "예외"와 "복구 가능 상태" 중 무엇으로 다룰지 일관성이 약해진다.
5. `/process`, `/text/translate`처럼 비슷하지만 완전히 같지 않은 흐름 사이에 중복이 많아진다.

그래서 이 프로젝트는 각 단계를 `Node`로 분리하고, 그 사이를 이어 주는 공통 메모리로 `VoiceWorkflowState`를 둔다.

---

## 4. 왜 `TypedDict(total=False)`인가

현재 선언은 다음과 같다.

```python
class VoiceWorkflowState(TypedDict, total=False):
    ...
```

이 선택에는 이유가 있다.

### 4.1 Node가 "전체 상태"를 반환하지 않기 때문이다

이 프로젝트의 node 함수들은 대부분 상태 전체를 다시 만드는 방식이 아니라, `변경된 조각만 반환`한다.

예를 들면:

- `translate_text`는 `{"translated_text": translated_text}`만 반환한다.
- `resolve_voice_id`는 `voice_id`, `voice_id_source`, `needs_voice_clone`만 반환한다.
- `finalize_response_metadata`는 `response_headers`, `status`만 반환한다.

즉, 이 구조는 "partial update" 스타일이다.  
그러므로 모든 필드가 항상 존재한다고 가정하는 엄격한 타입보다는, `상황에 따라 생기는 필드`를 허용하는 느슨한 상태 타입이 필요하다.

### 4.2 모든 route가 같은 필드를 쓰지 않기 때문이다

`/process`와 `/text/translate`는 같은 State를 공유하지만 필요한 필드가 다르다.

- `/process`는 `temp_path`, `original_ext`, `voice_sample_path`가 중요하다.
- `/text/translate`는 오디오 입력이 없으므로 이 필드들이 없어도 된다.
- `/text`는 현재 graph를 쓰지 않지만 `route` 리터럴에 포함되어 있어, 장기적으로 같은 상태 계약에 흡수될 가능성을 열어 둔다.

즉, 필드를 전부 required로 만들면 route별로 불필요한 더미 값을 채워야 한다. 그건 오히려 설계를 왜곡한다.

### 4.3 이 프로젝트는 "점진적으로 풍부해지는 상태"를 사용한다

State는 시작 시점엔 빈칸이 많고, 노드를 거치며 채워진다.

예:

1. endpoint는 `request_id`, `user_id`, `target_lang`, `temp_path` 정도만 넣는다.
2. `detect_audio_format`이 `should_convert_audio`, `voice_sample_path`를 채운다.
3. `transcribe_audio`가 `source_text`, `detected_source_language`를 채운다.
4. `translate_text`가 `translated_text`를 채운다.
5. `synthesize_speech`가 `audio_bytes`를 채운다.
6. `finalize_response_metadata`가 `response_headers`, `status=completed`를 채운다.

이런 흐름에는 "처음부터 완성된 객체"보다 "점차 완성되는 사전형 상태"가 더 잘 맞는다.

### 4.4 왜 `dataclass`나 Pydantic model이 아닌가

현재 코드 기준으로 보면 이유는 실용성이다.

- node가 부분 상태만 반환하기 쉽다.
- route별 optional 필드를 자연스럽게 담을 수 있다.
- endpoint와 graph 사이에 dict 그대로 전달하기 쉽다.
- LangGraph의 상태 병합 방식과 맞물리기 좋다.

즉, 이 State는 "도메인 엔티티"라기보다 `workflow envelope`에 가깝다. 그래서 현재는 `TypedDict(total=False)`가 가장 마찰이 적다.

---

## 5. 이 State 설계의 핵심 원칙

현재 `VoiceWorkflowState`는 다음 원칙으로 읽는 것이 가장 정확하다.

### 5.1 Node 간 전달해야 하는 값만 올린다

단순히 한 함수 안에서 잠깐 쓰고 끝나는 지역값은 State에 올릴 필요가 없다.  
반대로 다음 단계나 routing이 읽어야 하는 값은 State에 있어야 한다.

예를 들어 `translated_text`는 반드시 State에 있어야 한다.

- TTS가 읽는다.
- 역번역 node가 읽는다.
- 최종 응답 저장 로직이 읽는다.

반면 번역 함수 내부의 HTTP response 객체 같은 것은 외부로 전파되지 않으므로 State에 없어도 된다.

### 5.2 데이터뿐 아니라 "제어 신호"도 State에 둔다

이 프로젝트에서 중요한 것은 결과값만이 아니다.  
"다음에 어디로 갈지"를 결정하는 플래그도 필요하다.

예:

- `should_convert_audio`
- `should_back_translate`
- `needs_voice_clone`
- `stale_voice_detected`
- `should_recreate_stale_voice`

이 값들은 비즈니스 데이터라기보다 `제어 데이터`다.  
하지만 LangGraph에서는 이런 제어 데이터도 결국 상태를 통해 전달된다.

### 5.3 에러도 상태로 표현한다

예외가 발생하면 runner가 `build_error_state`를 통해 다음 값을 채운다.

- `status = "failed"`
- `error_code`
- `error_message`

즉, 실패가 단순히 stack trace로 끝나는 것이 아니라, endpoint가 읽을 수 있는 `구조화된 실패 결과`로 변환된다.

### 5.4 HTTP 응답 재료도 State에 둔다

`response_headers`, `audio_bytes`는 서비스나 endpoint만의 관심사처럼 보일 수 있다.  
그런데 현재 구조에서는 graph가 이미 최종 산출물 대부분을 만들어 낸다.

그래서 endpoint는:

- graph를 실행하고
- `status`를 보고 성공/실패를 판단하고
- 성공이면 State에서 필요한 값을 읽어 HTTP 응답으로 변환한다

이 설계는 endpoint를 얇게 유지하는 데 유리하다.

---

## 6. 필드 그룹별 상세 설명

`VoiceWorkflowState`의 필드는 성격상 크게 여섯 그룹으로 나뉜다.

1. 요청 정체성과 route 구분
2. 입력 의미 정보
3. 파일/리소스 경로 정보
4. 처리 결과 정보
5. 분기 및 복구 제어 정보
6. 종료 상태와 관측성 정보

아래에서 하나씩 본다.

---

## 7. 요청 정체성과 route 구분 필드

### 7.1 `request_id`

이 값은 workflow 실행 단위를 식별하는 키다.

현재 코드에서 역할은 다음과 같다.

- endpoint가 요청마다 생성한다.
- 결과 저장 디렉터리 이름으로 사용된다.
- 내부 오디오 조회 API의 키가 된다.
- 로그와 예외 상황에서 추적 식별자로 사용된다.

즉, `request_id`는 단순 응답 값이 아니라 `실행 추적용 상관관계 ID`다.

왜 State에 있어야 하냐면, 최종 저장과 실패 변환까지 같은 실행 단위를 계속 식별해야 하기 때문이다.

### 7.2 `route`

현재 타입은 다음 세 가지다.

- `"process"`
- `"text"`
- `"text_translate"`

현재 graph 구현은 `/process`, `/text/translate`에 집중되어 있지만 `route`는 더 넓게 잡혀 있다. 이건 두 가지 의미가 있다.

1. 하나의 공통 workflow state 계약으로 여러 endpoint 흐름을 포괄하려는 의도
2. 나중에 `/text`도 graph로 흡수할 수 있도록 여지를 둔 것

왜 이런 필드가 필요하냐면, 같은 상태 객체를 여러 workflow가 공유할 때 "이 실행이 어떤 종류인지"가 드러나야 하기 때문이다.

현재 코드에서는 `route`를 직접 분기 조건으로 많이 쓰지는 않는다.  
하지만 상태 계약 차원에서는 여전히 유효하다. 이 값이 있으면 runner/logging/telemetry/policy layer를 나중에 붙이기 쉽다.

### 7.3 `user_id`

이 프로젝트에서 거의 모든 핵심 동작은 사용자 기준으로 동작한다.

- 저장된 `voice_id` 조회
- voice clone 재사용
- 결과 캐시 사용자 분리
- 결과 접근 권한 확인

즉, 이 workflow는 익명 파이프라인이 아니라 `user-scoped workflow`다.  
따라서 `user_id`는 거의 모든 route의 필수 핵심값이다.

---

## 8. 입력 의미 정보 필드

### 8.1 `input_text`

이 값은 텍스트 기반 요청에서 직접 들어오는 원문 입력이다.

현재 `/text/translate` 초기화 노드에서:

- 공백 제거를 하고
- `source_text`에도 같은 값을 넣는다

왜 둘 다 필요하냐면 역할이 다르기 때문이다.

- `input_text`는 "사용자가 넣은 직접 입력"이다.
- `source_text`는 "현재 번역의 원문으로 채택된 텍스트"다.

현재 텍스트 흐름에서는 두 값이 같지만, 장기적으로는 달라질 수 있다.

예:

- 입력 정규화
- 금칙어 치환
- 전처리 후 원문 확정

즉, `input_text`를 분리해 둔 것은 나중에 원본 입력과 workflow 원문을 구분할 수 있게 하려는 여지로 읽을 수 있다.

### 8.2 `target_lang`

모든 번역 route의 핵심 입력이다.

이 값은:

- 초기 검증 대상이고
- 번역 서비스 호출 입력이며
- 로그/응답 구성에도 쓰인다

왜 State에 둬야 하냐면 번역 node만 쓰는 값이 아니기 때문이다.  
초기화, 번역, 로깅, 캐시 fingerprint 구성까지 여러 계층이 소비한다.

### 8.3 `domain`

이 값은 번역 정책 보정용 메타데이터다.

현재 `translation_service.translate_text(...)` 호출 시 전달된다.  
즉, 번역 모델이 같은 문장이라도 어떤 도메인인지에 따라 어투나 용어를 다르게 잡을 수 있도록 하는 확장 포인트다.

왜 선택(optional)이냐면 모든 요청이 도메인을 명시하지는 않기 때문이다.

### 8.4 `glossary_terms`

이 값은 용어집 기반 번역 제어를 위한 필드다.

현재 endpoint에서 JSON을 파싱해 list[dict] 형태로 넣고, 번역 서비스에 그대로 전달한다.

왜 State에 있냐면:

- endpoint가 파싱한 구조화 입력을 graph가 그대로 이어받아야 하고
- 번역 정책은 node 내부 로컬 하드코딩이 아니라 요청별 상태로 전달되어야 하기 때문이다

또한 초기화 노드에서 기본값 `[]`로 정규화하는 이유도 중요하다.  
번역 node가 `None` 처리 분기를 매번 하지 않도록, 상태 계약 차원에서 입력을 평탄화해 두는 것이다.

---

## 9. 파일/리소스 경로 정보 필드

### 9.1 `original_filename`

업로드 파일의 원래 이름이다.

현재 graph 내부 소비는 크지 않지만, 이 필드는 의미가 있다.

- 디버깅
- 저장 정책 확장
- 사용자-facing 메타데이터 확장
- MIME/확장자 보조 판단

즉, 지금 당장 핵심 분기에 쓰이지 않더라도, "요청의 원본 맥락"을 유지하는 값이다.

### 9.2 `original_ext`

실제 분기에 중요한 필드다.

`detect_audio_format`은 이 값을 보고 `should_convert_audio`를 결정한다.

왜 파일 전체 객체를 State에 두지 않고 확장자만 두느냐?

- graph는 파일 스트림 객체 자체보다 `분기 판단에 필요한 최소 정보`만 알면 된다.
- endpoint는 이미 파일 저장을 끝냈고, graph는 경로 기반으로 처리하면 충분하다.

즉, State는 "파일 업로드 세션 객체"가 아니라 "후속 처리에 필요한 정제된 입력"만 가진다.

### 9.3 `temp_path`

`/process`의 핵심 입력 경로다.

이 경로는:

- 포맷 판별
- WAV 변환
- STT fallback 입력
- cleanup

에 사용된다.

즉, `temp_path`는 오디오 기반 workflow의 출발점이다.

왜 State에 두느냐는 질문에는 답이 명확하다.  
오디오 처리와 정리 단계가 서로 다른 node/finally 블록에 흩어져 있기 때문이다. 경로를 공통 상태로 들고 있어야 정리 책임을 분산시킬 수 있다.

### 9.4 `wav_path`

이 값은 변환된 WAV 파일의 경로다.

왜 `temp_path`와 분리하냐면 둘은 수명이 다르고, 의미도 다르기 때문이다.

- `temp_path`: 사용자가 업로드한 원본 임시 파일
- `wav_path`: 내부 처리용으로 생성한 파생 산출물

이 둘을 분리하면 cleanup, 디버깅, 장애 분석이 쉬워진다.  
"무엇이 입력이었고 무엇이 전처리 결과였는지"가 명확해지기 때문이다.

### 9.5 `voice_sample_path`

이 필드는 현재 State 설계에서 특히 중요하다.  
왜냐하면 `transcribe_audio`, `clone_voice`, `recreate_voice`가 모두 이 값을 기반으로 움직이기 때문이다.

이 필드가 해결하는 문제는 다음과 같다.

- 입력이 WebM이면 WAV로 변환해야 한다.
- 입력이 이미 적절한 형식이면 원본 파일을 그대로 써도 된다.
- 그런데 이후 단계는 "원본이냐 변환본이냐"를 신경 쓰고 싶지 않다.

그래서 설계는 이렇게 된다.

1. `detect_audio_format`이 변환 여부를 판단한다.
2. 변환이 필요 없으면 `voice_sample_path = temp_path`
3. 변환이 필요하면 나중에 `convert_audio_if_needed`가 `voice_sample_path = wav_path`

즉, `voice_sample_path`는 "후속 단계가 믿고 쓸 수 있는 canonical audio path"다.

이 필드를 둔 덕분에 후속 node는:

- "원본을 써야 하나?"
- "WAV를 써야 하나?"

같은 조건을 다시 판단하지 않아도 된다.

---

## 10. 처리 결과 정보 필드

### 10.1 `source_text`

이 값은 번역의 실제 원문이다.

경로에 따라 생성 방식이 다르다.

- `/process`: STT 결과가 들어간다.
- `/text/translate`: `input_text` 정규화 결과가 들어간다.

즉, `source_text`는 route별 입력 차이를 흡수한 뒤의 통합 원문 표현이다.

왜 중요한가?

- 번역 node가 읽는다.
- 역번역 node가 참고한다.
- 최종 응답 JSON에 포함된다.
- 로그에 쓰인다.

이 필드가 있어서 번역 이후 단계는 "이 원문이 음성에서 왔는지 텍스트에서 왔는지"를 굳이 신경 쓰지 않아도 된다.

### 10.2 `detected_source_language`

STT 결과에서 감지된 언어다.

이 값은 겉보기보다 중요하다.

- 역번역 시 원문 언어 추정 정확도를 높여 준다.
- 응답 헤더에 담아 클라이언트가 참고할 수 있다.
- 나중에 language auto-detect 정책으로 확장하기 좋다.

현재 테스트도 이 값이 있으면 `back_translate_text`가 그것을 우선 사용한다는 점을 검증한다.  
즉, 이 필드는 단순 부가 정보가 아니라 `품질 보정용 상태`다.

### 10.3 `translated_text`

번역 결과다.

이 값은 사실상 workflow의 핵심 산출물 중 하나다.  
이후 단계 대부분이 이 값을 사용한다.

- 역번역
- TTS
- 응답 저장
- 로깅

그래서 이 값은 절대 node 로컬에 머물 수 없고, 반드시 State에 올라와야 한다.

### 10.4 `back_translated_text`

이 값은 역번역 결과다.

현재 코드상 직접 분기를 바꾸지는 않지만, 여전히 State에 있는 이유가 분명하다.

- 품질 확인용 산출물이다.
- 응답에 포함된다.
- 나중에 품질 평가 loop를 붙일 수 있다.

즉, 현재는 "관측용 결과"에 가깝지만, 향후에는 "재시도 판단 근거"로 승격될 수 있는 상태다.

### 10.5 `voice_id`

이 값은 TTS의 핵심 키다.

`voice_id`가 왜 State 핵심 필드냐면, 이 프로젝트의 음성 생성은 "사용자 고유 목소리"를 재사용해야 하기 때문이다.

생성 경로는 여러 가지다.

- 기존 저장값 재사용
- 새 clone
- stale voice 복구 후 재생성

즉, `voice_id`는 단순 입력이 아니라 `workflow가 찾아내거나 만들어 내는 중간 결과`다.

### 10.6 `voice_id_source`

이 필드는 특히 설계 의도가 잘 드러난다.

가능한 값:

- `"cache"`
- `"cloned"`
- `"recreated"`

이 값은 현재 직접 HTTP 응답에 노출되지는 않지만, 매우 유용한 메타데이터다.

- 현재 사용된 voice가 어디서 왔는지 설명 가능
- 장애 분석 시 clone 과다 발생 여부 파악 가능
- telemetry/metrics에 활용 가능

즉, "무슨 값이냐"만이 아니라 "어떻게 얻었냐"도 상태로 남긴 것이다.  
이건 오케스트레이션 관점에서 좋은 설계다.

### 10.7 `response_headers`

왜 이걸 endpoint가 만들지 않고 State에 두느냐는 질문이 나올 수 있다.

현재 구조에서 `finalize_response_metadata` node는 workflow 완료 직전 다음을 결정한다.

- 어떤 헤더를 응답에 실을지
- 상태를 `completed`로 바꿀지

이 설계의 장점은 명확하다.

- endpoint가 graph 내부 세부 규칙을 몰라도 된다.
- 헤더 정책이 바뀌어도 workflow 계층에서 관리할 수 있다.
- graph가 "무엇을 결과로 제공할지"를 더 완결적으로 책임진다.

즉, `response_headers`는 HTTP 구현 세부사항이 아니라 `workflow output contract`로 취급되고 있다.

### 10.8 `audio_bytes`

최종 음성 바이트다.

왜 스트림을 바로 endpoint로 넘기지 않고 바이트를 State에 담느냐?

현재 프로젝트는 동기형 workflow 결과를 한 번에 받아:

- `/process`에서는 저장도 하고
- `/text/translate`에서는 즉시 HTTP 응답으로도 쓰고
- 로그에도 크기를 남긴다

즉, `audio_bytes`는 단일 소비용이 아니라 여러 후처리 단계가 함께 쓰는 결과다.

물론 trade-off도 있다.

- 큰 오디오를 메모리에 올려야 한다.

하지만 현재 구조는 다음을 우선한다.

- 구현 단순성
- endpoint/graph/result storage 간 데이터 전달 단순화
- 테스트 용이성

즉, 현재는 streaming-first 설계보다 `state-contained result` 설계를 택한 것이다.

---

## 11. 분기 및 복구 제어 필드

이 그룹은 이 State 설계의 핵심이다.  
이 프로젝트는 단순 선형 파이프라인이 아니라 "조건이 있는 워크플로"이기 때문이다.

### 11.1 `should_convert_audio`

입력 오디오를 변환해야 하는지 나타낸다.

중요한 점은 "변환을 수행한 결과"와 "변환이 필요한지에 대한 판단"을 분리했다는 것이다.

- 판단: `should_convert_audio`
- 결과: `wav_path`, `voice_sample_path`

이렇게 분리해야 routing 함수가 깔끔해진다.

```python
return "convert_audio_if_needed" if state.get("should_convert_audio") else "transcribe_audio"
```

즉, 이 필드는 실제 데이터가 아니라 그래프 엣지를 선택하는 신호다.

### 11.2 `should_back_translate`

역번역은 품질 확인에는 유용하지만, 항상 필수는 아니다.

그래서 이 값을 별도 플래그로 둔다.

장점:

- 비용 제어 가능
- 지연 시간 제어 가능
- endpoint/policy 별로 켜고 끌 수 있음

현재는 기본적으로 `True`지만, 설계상 "선택 가능한 단계"라는 점을 분명히 드러낸다.

### 11.3 `needs_voice_clone`

voice 조회 결과를 다음 분기에서 다시 해석하지 않기 위해 둔 필드다.

`resolve_voice_id`는 단순히 `voice_id`만 채우는 것이 아니라:

- `voice_id`
- `voice_id_source`
- `needs_voice_clone`

을 함께 채운다.

왜 좋은가?

- routing 함수는 서비스 저장소 조회를 다시 하지 않아도 된다.
- "값의 부재"와 "다음 행동"이 분리된다.

즉,

- `voice_id is None`은 데이터 상태
- `needs_voice_clone`은 의사결정 상태

다. 이 둘을 구분한 것은 워크플로 표현을 더 명시적으로 만든다.

### 11.4 `stale_voice_detected`

이 필드는 매우 중요하다.  
왜냐하면 이 프로젝트는 ElevenLabs 쪽 상태와 로컬 저장 상태가 어긋날 수 있기 때문이다.

예를 들어 로컬 DB에는 `voice_id`가 있지만, 실제 외부 서비스에서는 삭제되었을 수 있다.

이때 `synthesize_speech`는 즉시 예외로 끝내지 않고:

- `stale_voice_detected = True`
- `audio_bytes = b""`

를 반환한다.

이건 설계적으로 큰 의미가 있다.

이 상황을 "복구 가능한 상태"로 승격했기 때문이다.

즉, stale voice는 일반 실패가 아니라:

1. 감지
2. 재생성 가능 여부 판단
3. 재생성
4. TTS 재시도

로 이어질 수 있는 특별한 상태다.

### 11.5 `should_recreate_stale_voice`

모든 route가 stale voice를 같은 방식으로 처리하지는 않는다.

현재 정책은 다음과 같다.

- `/process`: 재생성 가능
- `/text/translate`: 자동 재생성하지 않고 재등록 요구

왜 차이가 나냐면 `/process`는 사용자의 음성 샘플을 현재 요청 안에 가지고 있기 때문이다.  
반면 `/text/translate`는 텍스트만 있으므로 새 voice를 만들 재료가 없다.

즉, 이 필드는 기술적 제약을 상태 플래그로 표현한 것이다.

이 선택이 중요한 이유는 "route별 복구 정책 차이"를 code path가 아니라 상태로 드러내기 때문이다.

---

## 12. 종료 상태와 관측성 필드

### 12.1 `status`

가능한 값:

- `"running"`
- `"completed"`
- `"failed"`

이 값은 workflow 전체 생명주기 상태다.

왜 필요한가?

- endpoint가 성공/실패를 공통 방식으로 판정한다.
- runner 예외 처리 결과를 구조화한다.
- 나중에 비동기/장기 실행으로 확장해도 상태 모델이 유지된다.

즉, `status`는 단순 플래그가 아니라 graph 결과를 HTTP 계층이 해석하는 기준점이다.

### 12.2 `error_code`

이 값은 실패 종류를 기계적으로 구분하기 위한 코드다.

현재 endpoint는 이 값으로 HTTP status를 매핑한다.

- `INPUT_VALIDATION_ERROR` -> 400
- `VOICE_LIMIT_REACHED`, `VOICE_REGISTRATION_REQUIRED` -> 409
- `STT_ERROR`, `TRANSLATION_ERROR`, `TTS_ERROR` -> 502

즉, 예외 타입을 endpoint가 직접 해석하지 않고, 상태의 `error_code`를 읽는다.  
이건 transport layer와 workflow layer를 느슨하게 분리하는 데 유리하다.

### 12.3 `error_message`

사람이 읽을 수 있는 실패 설명이다.

왜 `error_code`만으로 충분하지 않냐면 운영과 디버깅에서는 구체 메시지가 필요하기 때문이다.

즉,

- `error_code`는 분류용
- `error_message`는 설명용

이다.

### 12.4 `logs`

현재 코드에서는 초기화만 하고 적극 활용하지 않는다.  
그렇다고 불필요한 필드는 아니다.

이 필드는 node별 breadcrumb를 상태에 남기려는 확장 포인트로 읽는 것이 맞다.

예를 들면 나중에:

- 어떤 노드를 통과했는지
- 어떤 정책 분기가 선택됐는지
- 어떤 fallback이 작동했는지

를 상태 자체에 남길 수 있다.

즉, `logs`는 미래의 추적성 강화를 위한 예약 공간이다.

### 12.5 `metrics`

이 값도 현재는 초깃값만 세팅한다.  
하지만 의도는 분명하다.

- 처리 시간
- 토큰 수
- 오디오 길이
- 재시도 횟수
- voice 생성 여부

같은 수치를 상태에 축적하기 위한 그릇이다.

즉, 이 State는 현재 기능만이 아니라 `운영 가능성`까지 염두에 두고 설계되어 있다.

---

## 13. 왜 `/process`와 `/text/translate`가 같은 State를 공유하는가

이 질문이 중요하다.  
겉보기에는 입력 형태가 다르니 각자 다른 상태 타입을 가져도 될 것처럼 보인다.

하지만 현재 공통 State를 쓰는 것이 더 실용적이다.

### 13.1 두 workflow가 실제로 많은 결과 구조를 공유한다

공통 필드:

- `user_id`
- `target_lang`
- `domain`
- `glossary_terms`
- `source_text`
- `translated_text`
- `back_translated_text`
- `voice_id`
- `audio_bytes`
- `response_headers`
- `status`
- `error_code`
- `error_message`

즉, 입력은 다르지만 중간 이후 단계는 상당 부분 겹친다.

### 13.2 node 재사용이 쉬워진다

현재 재사용되는 node:

- `translate_text`
- `back_translate_text`
- `synthesize_speech`
- `finalize_response_metadata`

State 계약이 공통이면 node를 route 간에 재사용하기 쉽다.

### 13.3 endpoint 결과 처리도 단순해진다

workflow 결과를 해석하는 기준이 비슷해진다.

- 성공이면 `status == completed`
- 실패면 `error_code`, `error_message`

즉, route별 차이는 graph 조립에서 처리하고, 상태 형식은 최대한 공유하는 전략이다.

### 13.4 공통 State의 단점도 있다

물론 단점도 있다.

- 어떤 필드는 특정 route에서만 의미가 있다.
- 상태 정의가 다소 넓어진다.
- 타입 차원에서 "이 route에서는 반드시 있어야 하는 필드"를 더 엄격히 표현하기 어렵다.

그럼에도 현재 프로젝트에서는 중복 감소와 재사용성이 더 큰 이득이다.

---

## 14. 현재 State 설계가 잘한 점

### 14.1 입력, 산출물, 분기 신호가 분리되어 있다

이 점이 좋다.

- 입력값은 입력값대로
- 중간 결과는 결과대로
- 분기 플래그는 제어 신호대로

읽을 수 있기 때문이다.

### 14.2 "canonical field"를 둬서 후속 node를 단순화했다

대표적으로 `voice_sample_path`가 그렇다.

이 필드 하나로:

- 원본 파일 사용
- 변환본 사용

차이를 숨기고 후속 node를 단순하게 만들었다.

### 14.3 stale voice를 예외가 아니라 상태로 표현했다

이건 워크플로 설계 관점에서 좋은 선택이다.

단순 실패가 아니라 복구 가능 시나리오를 graph로 풀어낼 수 있게 되었기 때문이다.

### 14.4 transport layer와 workflow layer가 느슨하게 결합되어 있다

endpoint는 내부 서비스 예외를 직접 다루지 않고, State의 `status`와 `error_code`를 읽는다.  
이 구조는 유지보수에 유리하다.

### 14.5 확장 포인트가 미리 확보되어 있다

`logs`, `metrics`, `voice_id_source`, `domain`, `glossary_terms`는 현재보다 미래를 더 많이 바라보는 필드다.  
즉, State가 지나치게 현재 한 번의 happy path에만 최적화되어 있지 않다.

---

## 15. 현재 State 설계의 한계와 주의점

좋은 점만 있는 것은 아니다. 현재 코드 기준으로 보면 몇 가지 한계도 분명하다.

### 15.1 `request_fingerprint`가 타입 선언에 없다

이건 현재 가장 눈에 띄는 타입 불일치다.

실제 `/process` endpoint는 초기 상태에 `request_fingerprint`를 넣고, `result_service.store_process_result(...)`도 그 값을 읽는다.

하지만 `VoiceWorkflowState` 선언에는 이 필드가 없다.

의미는 분명하다.

- 런타임 동작은 가능하다.
- 그러나 타입 계약 문서화는 불완전하다.

즉, 현재 State는 "실제 사용하는 모든 키"를 완전히 반영하지 못하고 있다.  
문서 기준으로는 이 필드를 추가하는 편이 더 일관적이다.

### 15.2 `logs`, `metrics`는 아직 실사용이 약하다

필드는 있지만 축적 로직이 거의 없다.  
즉, 설계 의도는 좋지만 아직 운영 가치로 fully realized 되지는 않았다.

### 15.3 공통 State라서 route별 필수 필드가 흐려진다

예를 들어:

- `/process`는 `temp_path`가 사실상 필수
- `/text/translate`는 필요 없음

이런 차이가 타입 수준에서 강하게 표현되지는 않는다.

즉, 현재 설계는 엄격한 정적 타입 안정성보다 구현 유연성을 우선한 것이다.

### 15.4 `audio_bytes`를 상태에 보관하는 방식은 메모리 비용이 있다

현재는 실용적이지만, 오디오가 길어지고 동시성이 높아지면 재검토할 수 있다.

예를 들면 장기적으로는:

- stream handle 전달
- 파일 저장 후 경로만 상태에 둠
- 비동기 저장/응답 분리

같은 방식이 더 적절할 수도 있다.

---

## 16. 필드 생명주기 관점에서 보는 State

이 State를 가장 잘 이해하는 방법은 필드 생명주기를 보는 것이다.

### 16.1 `/process` 기준

1. endpoint가 초기 입력을 넣는다.
   `request_id`, `user_id`, `target_lang`, `domain`, `glossary_terms`, `original_ext`, `temp_path`
2. 초기화 node가 제어 기본값을 넣는다.
   `status`, `should_back_translate`, `stale_voice_detected`, `needs_voice_clone`, `should_recreate_stale_voice`
3. 오디오 판별/변환이 오디오 경로 관련 필드를 정제한다.
   `should_convert_audio`, `wav_path`, `voice_sample_path`
4. STT가 원문 관련 필드를 만든다.
   `source_text`, `detected_source_language`
5. 번역이 텍스트 산출물을 만든다.
   `translated_text`, `back_translated_text`
6. voice lookup/clone이 음성 식별자를 만든다.
   `voice_id`, `voice_id_source`, `needs_voice_clone`
7. TTS가 최종 결과를 만든다.
   `audio_bytes`, `stale_voice_detected`
8. 마감 node가 응답 메타를 만든다.
   `response_headers`, `status=completed`

즉, State는 처음부터 완성된 객체가 아니라 `워크플로 진행에 따라 점진적으로 조립되는 결과물`이다.

### 16.2 `/text/translate` 기준

1. endpoint가 텍스트 입력을 넣는다.
   `request_id`, `user_id`, `input_text`, `target_lang`, `domain`, `glossary_terms`
2. 초기화 node가 원문을 확정한다.
   `source_text = input_text.strip()`
3. 기존 `voice_id`를 강제 조회한다.
4. 번역/역번역/TTS를 수행한다.
5. stale voice면 자동 재생성이 아니라 실패 상태로 전환한다.

즉, 같은 State를 쓰지만 `/process`보다 훨씬 짧은 경로를 따른다.

---

## 17. 왜 "State가 크다"는 것이 꼭 나쁜 것은 아닌가

상태 필드가 많아 보이면 흔히 "너무 큰 객체 아니냐"는 질문이 나온다.

그런데 이 프로젝트에서는 어느 정도 큰 State가 합리적이다.

이유:

1. workflow 단계가 많다
2. route 간 공유 필드가 많다
3. 분기 신호가 명시적으로 필요하다
4. endpoint를 얇게 유지하려면 출력 재료도 상태에 있어야 한다

중요한 것은 필드 수 자체가 아니라 `필드 역할이 섞여 있지 않은가`다.  
현재 State는 넓지만, 비교적 역할 구분은 명확한 편이다.

---

## 18. 앞으로 개선한다면 좋은 방향

현재 설계를 유지하되 더 다듬는다면 다음 순서가 좋다.

### 18.1 `request_fingerprint`를 State 타입에 반영

가장 먼저 맞춰야 할 부분이다.  
실사용 키와 타입 선언을 일치시키는 것이 우선이다.

### 18.2 route별 보조 타입 도입 검토

예:

- `BaseWorkflowState`
- `ProcessWorkflowState`
- `TextTranslateWorkflowState`

이렇게 나누면 더 엄격한 문서화가 가능하다.  
다만 현재 코드 복잡도 대비 꼭 필요한 단계는 아니다.

### 18.3 `logs`, `metrics` 실제 적재 강화

이 필드는 지금보다 잘 활용될 여지가 크다.

- 단계별 소요 시간
- clone/recreate 횟수
- 캐시 hit 여부
- 번역 provider 메타데이터

등을 넣으면 운영 가시성이 좋아진다.

### 18.4 대용량 오디오 대응 시 `audio_bytes` 전략 재검토

현재는 적절하지만, 규모가 커지면 메모리 전략을 다시 봐야 한다.

---

## 19. 최종 정리

현재 `VoiceWorkflowState`가 이렇게 설계된 이유는, 이 프로젝트가 단순 endpoint 로직이 아니라 `상태 기반 멀티스텝 워크플로`이기 때문이다.

이 State는 다음을 동시에 담당한다.

- 요청 입력 계약
- node 간 중간 데이터 전달
- routing 판단 근거
- 복구 전략 신호
- 최종 응답/저장 재료
- 실패 상태 표현

그래서 필드가 많은 것은 우연이 아니라 구조적 결과다.

특히 이 설계에서 중요한 포인트는 다음 네 가지다.

1. `TypedDict(total=False)`로 route별/단계별 부분 상태 갱신을 허용했다.
2. `voice_sample_path` 같은 canonical field로 후속 node를 단순화했다.
3. `stale_voice_detected`, `should_recreate_stale_voice`로 복구 정책을 상태로 표현했다.
4. `status`, `error_code`, `error_message`, `response_headers`, `audio_bytes`까지 State에 올려 endpoint를 얇게 유지했다.

즉, 이 프로젝트의 State는 "값을 많이 들고 있는 dict"가 아니라,  
`이 워크플로가 무엇을 알고 있고, 어디까지 왔고, 다음에 무엇을 해야 하는지 표현하는 실행 계약`이다.

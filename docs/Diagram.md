# Voice Translation Server 아키텍처 다이어그램

![VoiceTwin AI Server Workflow](./assets/project_workflow.png)

`project_workflow.png`는 현재 코드 기준의 전체 요청 흐름과 LangGraph 분기를 한 장으로 정리한 PNG 버전이다.

## 1. 문서 목적

이 문서는 현재 `ai-server`의 LangGraph 기반 구조를 다이어그램 중심으로 설명하기 위한 문서다.

텍스트 설명은 [Detail.md](./Detail.md)에 있고,  
이 문서는 "한눈에 구조를 설명하는 자료"에 가깝다.

면접, 포트폴리오, 발표 자료, 팀 온보딩 문서에서 바로 활용할 수 있도록 Mermaid 다이어그램 중심으로 정리했다.

---

## 2. 전체 계층 구조

```mermaid
flowchart TB
    Client[Frontend / Spring Backend]
    Endpoint[FastAPI Endpoint Layer]
    Runner[Graph Runner Layer]
    Graph[LangGraph Orchestration Layer]
    Node[Workflow Node Layer]
    Service[Service Layer]
    External[OpenAI / ElevenLabs / SQLite / File System]

    Client --> Endpoint
    Endpoint --> Runner
    Runner --> Graph
    Graph --> Node
    Node --> Service
    Service --> External
```

### 설명

- `Endpoint Layer`
  - HTTP 요청 파싱
  - JWT 인증
  - graph 초기 state 구성
  - graph 결과를 HTTP 응답으로 변환
- `Runner Layer`
  - graph 실행 감싸기
  - 실패 시 workflow error state 생성
  - cleanup 보조
- `LangGraph Layer`
  - 상태 전이 정의
  - node 연결
  - 분기 구조 정의
- `Node Layer`
  - 실제 업무 단계 단위
- `Service Layer`
  - 외부 API 호출 및 저장소 처리

---

## 3. 현재 주요 파일 관계

```mermaid
flowchart LR
    VT[voice_translation.py]
    RUN[runner.py]
    VP[voice_process_graph.py]
    TT[text_translate_graph.py]
    N[nodes.py]
    R[routing.py]
    S[state.py]
    E[errors.py]
    STT[stt_service.py]
    TR[translation_service.py]
    VS[voice_service.py]
    AS[audio_service.py]
    STORE[voice_store.py]

    VT --> RUN
    VT --> E
    RUN --> VP
    RUN --> TT
    VP --> N
    VP --> R
    VP --> S
    TT --> N
    TT --> R
    TT --> S
    N --> E
    N --> STT
    N --> TR
    N --> VS
    N --> AS
    VS --> STORE
```

### 설명

- endpoint는 runner만 호출한다
- runner는 어떤 graph를 실행할지 결정한다
- graph는 node와 routing을 이용해 흐름을 조립한다
- node는 service layer를 호출한다
- service는 실제 외부 API와 저장소를 다룬다

---

## 4. `/process` 전체 흐름

```mermaid
flowchart TD
    A[POST /api/v1/voice/process] --> B[파일 저장]
    B --> C[initial state 생성]
    C --> D[run_voice_process_workflow]
    D --> E[voice_process_graph.invoke]
    E --> F[응답 state 반환]
    F --> G[HTTP Response 변환]
    G --> H[audio/mpeg + headers]
```

### endpoint 관점 요약

`/process` endpoint는 이제 직접 STT/번역/TTS를 수행하지 않는다.  
대신:

1. 입력을 파싱하고
2. 초기 state를 만들고
3. runner를 호출하고
4. graph 결과를 응답으로 변환한다

즉, endpoint는 transport layer 역할만 담당한다.

---

## 5. `/process` LangGraph 구조

```mermaid
flowchart TD
    START([START]) --> INIT[initialize_process_request]
    INIT --> DETECT[detect_audio_format]

    DETECT -->|webm| CONVERT[convert_audio_if_needed]
    DETECT -->|other| STT[transcribe_audio]

    CONVERT --> STT
    STT --> TRANSLATE[translate_text]

    TRANSLATE -->|back translation on| BACK[back_translate_text]
    TRANSLATE -->|skip| RESOLVE[resolve_voice_id]

    BACK --> RESOLVE

    RESOLVE -->|voice exists| TTS[synthesize_speech]
    RESOLVE -->|voice missing| CLONE[clone_voice]

    CLONE --> TTS

    TTS -->|stale voice & recreate allowed| RECREATE[recreate_voice]
    TTS -->|normal| FINAL[finalize_response_metadata]

    RECREATE --> TTS
    FINAL --> CLEANUP[cleanup_temp_files]
    CLEANUP --> END([END])
```

### 핵심 포인트

- 업로드된 음성에서 텍스트를 뽑고 번역하는 full workflow
- voice가 없으면 clone 가능
- stale voice가 나오면 재생성 후 재시도 가능
- 가장 복잡한 graph이며 recovery path가 명확히 존재한다

---

## 6. `/text/translate` 전체 흐름

```mermaid
flowchart TD
    A[POST /api/v1/voice/text/translate] --> B[initial state 생성]
    B --> C[run_text_translate_workflow]
    C --> D[text_translate_graph.invoke]
    D --> E[응답 state 반환]
    E --> F[HTTP Response 변환]
    F --> G[audio/mpeg + headers]
```

### endpoint 관점 요약

`/text/translate`도 이제 endpoint 내부에서 번역/TTS를 직접 수행하지 않는다.  
`/process`와 동일하게 graph 결과를 받아 응답으로 바꾸는 구조다.

---

## 7. `/text/translate` LangGraph 구조

```mermaid
flowchart TD
    START([START]) --> INIT[initialize_text_translate_request]
    INIT --> REQUIRE[require_existing_voice_id]
    REQUIRE --> TRANSLATE[translate_text]

    TRANSLATE -->|back translation on| BACK[back_translate_text]
    TRANSLATE -->|skip| TTS[synthesize_speech]

    BACK --> TTS

    TTS -->|normal| FINAL[finalize_response_metadata]
    TTS -->|stale voice| CLEAR[clear_stale_voice]

    FINAL --> END([END])
    CLEAR --> END
```

### 핵심 포인트

- `/process`와 다르게 voice가 반드시 이미 있어야 한다
- stale voice여도 재생성하지 않는다
- stale voice면 저장된 `voice_id`를 지우고 `409`로 재등록을 유도한다

즉, 비슷한 workflow처럼 보여도 recovery policy가 다르기 때문에 별도 graph로 분리했다.

---

## 8. stale `voice_id` 정책 비교

```mermaid
flowchart LR
    TTS[TTS 중 VoiceNotFoundError 발생]

    TTS --> P1[/process/]
    TTS --> P2[/text/translate/]

    P1 --> R1[recreate_voice]
    R1 --> R2[TTS 재시도]

    P2 --> C1[clear_stale_voice]
    C1 --> C2[voice_id 삭제]
    C2 --> C3[409 반환]
```

### 설명

이 차이는 현재 아키텍처의 핵심이다.

- `/process`는 입력 음성이 있으므로 복구 가능
- `/text/translate`는 입력 텍스트만 있으므로 복구 불가

그래서 같은 stale voice 상황이라도 workflow 정책이 다르다.

이 정책은 endpoint if문이 아니라 `state + routing + node`로 표현된다.

---

## 9. State 구조 개념도

```mermaid
flowchart TB
    State[VoiceWorkflowState]

    State --> Input[입력 상태]
    State --> Runtime[실행 중 상태]
    State --> Control[분기 제어 상태]
    State --> Output[응답/오류 상태]

    Input --> I1[user_id]
    Input --> I2[input_text]
    Input --> I3[target_lang]
    Input --> I4[domain]
    Input --> I5[glossary_terms]
    Input --> I6[temp_path]

    Runtime --> R1[source_text]
    Runtime --> R2[detected_source_language]
    Runtime --> R3[translated_text]
    Runtime --> R4[back_translated_text]
    Runtime --> R5[voice_id]
    Runtime --> R6[audio_bytes]

    Control --> C1[should_back_translate]
    Control --> C2[needs_voice_clone]
    Control --> C3[stale_voice_detected]
    Control --> C4[should_recreate_stale_voice]

    Output --> O1[status]
    Output --> O2[error_code]
    Output --> O3[error_message]
    Output --> O4[response_headers]
```

### 설명

State는 단순 데이터 모음이 아니라 workflow를 제어하는 중심이다.

- Node는 state를 읽고 수정한다
- Routing은 state를 보고 분기한다
- Runner는 state를 실행 결과로 받는다
- Endpoint는 state를 HTTP 응답으로 바꾼다

즉, State는 이 아키텍처의 공통 언어다.

---

## 10. Node 역할 분류

```mermaid
flowchart TB
    Nodes[Workflow Nodes]

    Nodes --> Init[초기화 Node]
    Nodes --> Audio[오디오 처리 Node]
    Nodes --> Translate[번역 Node]
    Nodes --> Voice[Voice 관리 Node]
    Nodes --> Output[응답/정리 Node]

    Init --> N1[initialize_process_request]
    Init --> N2[initialize_text_translate_request]

    Audio --> N3[detect_audio_format]
    Audio --> N4[convert_audio_if_needed]
    Audio --> N5[transcribe_audio]

    Translate --> N6[translate_text]
    Translate --> N7[back_translate_text]

    Voice --> N8[resolve_voice_id]
    Voice --> N9[require_existing_voice_id]
    Voice --> N10[clone_voice]
    Voice --> N11[recreate_voice]
    Voice --> N12[clear_stale_voice]
    Voice --> N13[synthesize_speech]

    Output --> N14[finalize_response_metadata]
    Output --> N15[cleanup_temp_files]
```

### 설명

Node는 "한 가지 책임을 가진 작은 작업 단위"다.  
이렇게 쪼개두면:

- 재사용 가능
- 테스트 가능
- graph 간 조합 가능
- 정책 차이만 분리 가능

---

## 11. Routing 역할

```mermaid
flowchart LR
    R1[route_after_audio_detection]
    R2[route_after_translation]
    R3[route_after_voice_lookup]
    R4[route_after_tts]

    R1 --> D1[변환 필요 여부 결정]
    R2 --> D2[역번역 수행 여부 결정]
    R3 --> D3[voice clone 필요 여부 결정]
    R4 --> D4[stale voice 복구 방식 결정]
```

### 설명

Routing은 "다음 node를 선택하는 정책 함수"다.

특히 `route_after_tts`는 현재 아키텍처에서 중요하다.

- 정상 응답으로 갈지
- voice를 재생성할지
- stale voice를 지우고 실패 처리할지

를 결정하기 때문이다.

---

## 12. Runner 역할

```mermaid
flowchart TD
    A[Endpoint] --> B[run_*_workflow]
    B --> C[graph lazy load]
    C --> D[graph.invoke]
    D --> E{성공 여부}
    E -->|성공| F[result state 반환]
    E -->|실패| G[build_error_state]
    G --> F
```

### 설명

Runner는 graph를 실행하는 어댑터다.

endpoint가 graph 내부를 직접 몰라도 되게 해주고,  
에러를 workflow state로 바꾸는 경계 역할을 한다.

즉, runner는 orchestration의 실행 관문이다.

---

## 13. Service Layer와 외부 시스템

```mermaid
flowchart LR
    Nodes[LangGraph Nodes] --> AS[audio_service]
    Nodes --> STT[stt_service]
    Nodes --> TS[translation_service]
    Nodes --> VS[voice_service]
    VS --> STORE[voice_store]

    STT --> OPENAI1[OpenAI STT]
    TS --> OPENAI2[OpenAI Translation]
    VS --> EL[ElevenLabs]
    STORE --> DB[(SQLite)]
    AS --> FS[(File System)]
```

### 설명

Service layer는 실제 외부 호출을 담당한다.

- `audio_service`
  - 파일 변환
- `stt_service`
  - 전사 + 감지 언어 반환
- `translation_service`
  - 번역 / 원문 언어 기준 역번역
- `voice_service`
  - voice 생성 / 재생성 / TTS
- `voice_store`
  - `user_id -> voice_id` 저장

LangGraph는 이 서비스들을 조합하는 오케스트레이터다.

---

## 14. 원문 언어 자동 감지 흐름

```mermaid
sequenceDiagram
    participant Client
    participant Endpoint
    participant Graph
    participant STT
    participant Response

    Client->>Endpoint: POST /process (audio)
    Endpoint->>Graph: initial state 전달
    Graph->>STT: transcribe_audio(file)
    STT-->>Graph: text + detected_language
    Graph->>Graph: state.detected_source_language 저장
    Graph->>Graph: back translation 시 원문 언어로 사용
    Graph-->>Endpoint: completed state + response_headers
    Endpoint-->>Client: audio/mpeg + X-Detected-Source-Language
```

### 설명

현재 자동 감지는 다음 방식으로 구현된다.

1. STT가 언어를 자동 감지한다
2. 감지 언어가 state에 저장된다
3. back translation 시 원문 언어 기준 검증에 사용된다
4. 응답 헤더 `X-Detected-Source-Language`로 클라이언트에 전달된다

즉, "원문 언어 자동 판단"은 별도 agent reasoning이 아니라,  
STT 결과를 workflow state로 올려 보내는 구조다.

---

## 15. 프론트/백엔드 계약 관점 요약

```mermaid
flowchart LR
    Old[기존 외부 계약]
    New[현재 외부 계약]

    Old --> Same1[API 경로 유지]
    Old --> Same2[JWT 인증 유지]
    Old --> Same3[요청 형식 유지]
    Old --> Same4[audio/mpeg 응답 유지]
    Old --> Same5[기존 헤더 유지]

    New --> Added[선택적 헤더 추가]
    Added --> H1[X-Detected-Source-Language]
```

### 설명

이 리팩터링의 중요한 원칙은 `외부 계약은 유지하고 내부 구조만 개선`하는 것이다.

즉:

- 프론트는 필수 수정 없이 기존 호출 가능
- 스프링 백엔드도 필수 수정 없이 동작 가능
- 필요하면 새 헤더만 활용 가능

---

## 16. 앞으로 확장 가능한 구조

```mermaid
flowchart TD
    Current[현재 구조]

    Current --> E1[source language auto detect 고도화]
    Current --> E2[domain policy node 추가]
    Current --> E3[quality evaluation loop]
    Current --> E4[model fallback]
    Current --> E5[/text graph 전환]
    Current --> E6[checkpoint / resume]
    Current --> E7[agentic decision layer]
```

### 설명

현재 구조는 단지 "리팩터링 완료"가 아니라,  
더 복잡한 workflow로 확장 가능한 기반을 만든 상태다.

특히 다음이 중요하다.

- 지금은 deterministic workflow
- 이후에는 policy-driven workflow
- 더 나아가 제한된 agentic workflow

로 확장할 수 있다.

---

## 17. 한 문장 요약

현재 이 시스템은 `FastAPI endpoint가 얇은 HTTP 경계 역할을 하고, LangGraph가 상태 기반 워크플로 오케스트레이션을 담당하며, service layer가 실제 OpenAI/ElevenLabs 작업을 수행하는 음성 번역 아키텍처`다.

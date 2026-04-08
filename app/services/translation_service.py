from __future__ import annotations

# GPT 번역 기능
import logging
from openai import OpenAI
from app.core.config import settings

client = OpenAI(api_key=settings.OPENAI_API_KEY)
logger = logging.getLogger(__name__)


# 번역 프롬프트에 삽입할 용어집 규칙 문자열을 만든다.
def _build_glossary_prompt(glossary_terms: list[dict]) -> str:
    if not glossary_terms:
        return ""

    rules: list[str] = []
    for term in glossary_terms:
        source_term = str(term.get("sourceTerm") or term.get("source") or "").strip()
        target_term = str(term.get("targetTerm") or term.get("target") or "").strip()
        if not source_term or not target_term:
            continue
        rules.append(f"- {source_term} => {target_term}")

    if not rules:
        return ""

    return (
        "다음 용어집 매핑은 반드시 우선 적용해. "
        "동일/유사 개념이 나오면 아래 표기를 최대한 그대로 사용해.\n"
        + "\n".join(rules)
    )


# 입력 텍스트를 목표 언어로 자연스럽게 번역한다.
def translate_text(
    text: str,
    target_lang: str,
    domain: str | None = None,
    glossary_terms: list[dict] | None = None,
    quality_feedback: str | None = None,
    retry_count: int = 0,
) -> str:
    domain_clause = f" 도메인은 {domain}야." if domain else ""
    glossary_clause = _build_glossary_prompt(glossary_terms or [])
    system_prompt = (
        f"너는 전문 통역사야.{domain_clause} "
        f"다음 문장을 {target_lang}로 자연스럽게 번역해줘. "
        "부가 설명 없이 번역된 문장만 출력해."
    )
    if glossary_clause:
        system_prompt += "\n" + glossary_clause
    if retry_count > 0 and quality_feedback:
        system_prompt += (
            "\n이전 번역 품질 평가에서 아래 문제가 발견되었어. "
            "같은 의미를 유지하면서 이 문제를 반드시 보완해.\n"
            f"- {quality_feedback}"
        )
    
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini", # 가성비 모델
            temperature=0,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text}
            ]
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.exception("Translation Error")
        raise RuntimeError(f"번역 실패: {e}") from e


# 번역 결과를 원문 언어로 되돌려 의미 보존 여부를 확인한다.
def back_translate_text(
    translated_text: str,
    source_text: str = "",
    source_language: str | None = None,
) -> str:
    if source_language:
        system_prompt = (
            "너는 번역 전문가야. "
            f"다음 문장을 원문의 언어인 {source_language}로 자연스럽게 다시 번역해줘. "
            "시스템 설명, 메타 설명, 부가 설명 없이 역번역된 문장만 출력해."
        )
        user_prompt = translated_text
    else:
        system_prompt = (
            "너는 번역 전문가야. "
            "다음 번역문을, 함께 제공된 원문이 사용한 것과 동일한 언어로 자연스럽게 다시 번역해줘. "
            "시스템 설명, 메타 설명, 부가 설명 없이 역번역된 문장만 출력해."
        )
        user_prompt = f"[원문]\n{source_text}\n\n[번역문]\n{translated_text}"

    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            temperature=0,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.exception("Back Translation Error")
        raise RuntimeError(f"역번역 실패: {e}") from e

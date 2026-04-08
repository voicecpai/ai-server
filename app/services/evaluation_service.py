from __future__ import annotations

import difflib
import re
from typing import Any

_TOKEN_PATTERN = re.compile(r"\w+", re.UNICODE)
_NUMBER_PATTERN = re.compile(r"\d+")


def _normalize_text(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


def _tokenize(text: str) -> list[str]:
    return _TOKEN_PATTERN.findall(_normalize_text(text))


def _extract_numbers(text: str) -> list[str]:
    return _NUMBER_PATTERN.findall(text or "")


def _sequence_similarity(left: str, right: str) -> float:
    normalized_left = _normalize_text(left)
    normalized_right = _normalize_text(right)
    if not normalized_left and not normalized_right:
        return 1.0
    if not normalized_left or not normalized_right:
        return 0.0
    return difflib.SequenceMatcher(None, normalized_left, normalized_right).ratio()


def _token_overlap_ratio(left: str, right: str) -> float:
    left_tokens = set(_tokenize(left))
    right_tokens = set(_tokenize(right))
    if not left_tokens and not right_tokens:
        return 1.0
    if not left_tokens or not right_tokens:
        return 0.0
    intersection = len(left_tokens & right_tokens)
    union = len(left_tokens | right_tokens)
    return intersection / union if union else 0.0


def _length_similarity(left: str, right: str) -> float:
    left_length = max(len((left or "").strip()), 1)
    right_length = max(len((right or "").strip()), 1)
    ratio = min(left_length, right_length) / max(left_length, right_length)
    return max(0.0, min(ratio, 1.0))


def _numbers_match_score(source_text: str, back_translated_text: str) -> float:
    source_numbers = _extract_numbers(source_text)
    back_numbers = _extract_numbers(back_translated_text)
    return 1.0 if source_numbers == back_numbers else 0.0


def _extract_glossary_target_terms(glossary_terms: list[dict[str, Any]] | None) -> list[str]:
    terms: list[str] = []
    for term in glossary_terms or []:
        if not isinstance(term, dict):
            continue
        target_term = str(term.get("targetTerm") or term.get("target") or "").strip()
        if target_term:
            terms.append(target_term)
    return terms


def _glossary_score(translated_text: str, glossary_terms: list[dict[str, Any]] | None) -> float:
    target_terms = _extract_glossary_target_terms(glossary_terms)
    if not target_terms:
        return 1.0

    normalized_translation = _normalize_text(translated_text)
    hits = sum(1 for term in target_terms if _normalize_text(term) in normalized_translation)
    return hits / len(target_terms)


def evaluate_translation_quality(
    *,
    source_text: str,
    translated_text: str,
    back_translated_text: str,
    glossary_terms: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    source = (source_text or "").strip()
    translated = (translated_text or "").strip()
    back_translated = (back_translated_text or "").strip()

    if not source:
        return {
            "score": 0.0,
            "level": "low",
            "passed": False,
            "reason": "원문 텍스트가 없어 번역 품질을 평가할 수 없습니다.",
        }
    if not translated:
        return {
            "score": 0.0,
            "level": "low",
            "passed": False,
            "reason": "번역 결과가 비어 있습니다.",
        }
    if not back_translated:
        return {
            "score": 0.0,
            "level": "low",
            "passed": False,
            "reason": "역번역 결과가 비어 있어 의미 보존 여부를 확인할 수 없습니다.",
        }

    sequence_score = _sequence_similarity(source, back_translated)
    overlap_score = _token_overlap_ratio(source, back_translated)
    length_score = _length_similarity(source, back_translated)
    number_score = _numbers_match_score(source, back_translated)
    glossary_score = _glossary_score(translated, glossary_terms)

    weighted_score = (
        sequence_score * 0.45
        + overlap_score * 0.2
        + length_score * 0.15
        + number_score * 0.1
        + glossary_score * 0.1
    )
    score = max(0.0, min(weighted_score, 1.0))
    if number_score < 1.0:
        score = min(score, 0.69)

    if score >= 0.85:
        level = "high"
    elif score >= 0.7:
        level = "medium"
    else:
        level = "low"

    reasons: list[str] = []
    if number_score < 1.0:
        reasons.append("숫자 정보가 역번역 과정에서 달라졌습니다.")
    if glossary_score < 1.0:
        reasons.append("용어집 표기가 번역문에 충분히 반영되지 않았습니다.")
    if sequence_score < 0.6:
        reasons.append("원문과 역번역의 의미 유사도가 낮습니다.")
    if overlap_score < 0.4:
        reasons.append("핵심 단어 보존 비율이 낮습니다.")
    if length_score < 0.5:
        reasons.append("원문 대비 역번역 길이 차이가 큽니다.")

    if not reasons:
        reasons.append("원문과 역번역의 의미 보존이 양호합니다.")

    return {
        "score": round(score, 4),
        "level": level,
        "passed": score >= 0.7,
        "reason": " ".join(reasons),
        "metrics": {
            "sequence_score": round(sequence_score, 4),
            "token_overlap_score": round(overlap_score, 4),
            "length_score": round(length_score, 4),
            "number_score": round(number_score, 4),
            "glossary_score": round(glossary_score, 4),
        },
    }

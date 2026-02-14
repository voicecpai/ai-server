# GPT 번역 기능
import logging
from openai import OpenAI
from app.core.config import settings

client = OpenAI(api_key=settings.OPENAI_API_KEY)
logger = logging.getLogger(__name__)

def translate_text(text: str, target_lang: str) -> str:
    system_prompt = f"너는 전문 통역사야. 다음 문장을 {target_lang}로 자연스럽게 번역해줘. 부가 설명 없이 번역된 문장만 출력해."
    
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini", # 가성비 모델
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text}
            ]
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.exception("Translation Error")
        raise RuntimeError(f"번역 실패: {e}")


def back_translate_text_to_korean(translated_text: str) -> str:
    system_prompt = (
        "너는 번역 전문가야. 다음 문장을 한국어(ko)로 자연스럽게 번역해줘. "
        "부가 설명 없이 번역된 한국어 문장만 출력해."
    )

    user_prompt = f"{translated_text}"

    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.exception("Back Translation(KO) Error")
        return ""

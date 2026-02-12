# GPT 번역 기능
from openai import OpenAI
from app.core.config import settings

client = OpenAI(api_key=settings.OPENAI_API_KEY)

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
        print(f"Translation Error: {e}")
        return text # 실패 시 원문 반환
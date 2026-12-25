from sarvamai import SarvamAI
from backend.config import SARVAM_API_KEY, SARVAM_LLM_MODEL


class LLMService:

    def __init__(self):
        self.client = SarvamAI(
            api_subscription_key=SARVAM_API_KEY
        )

    def generate(
        self,
        user_message: str,
        system_prompt: str = "You are a helpful assistant."
    ) -> str:

        response = self.client.chat.completions(
            model=SARVAM_LLM_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": system_prompt
                },
                {
                    "role": "user",
                    "content": user_message
                }
            ]
        )

        content = response.choices[0].message.content

        if not content:
            raise RuntimeError("LLM returned an empty response")

        return content
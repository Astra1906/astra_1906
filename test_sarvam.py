from backend.services.llm_service import LLMService

llm = LLMService()

response = llm.generate(
    user_message=(
        "My father has an important interview tomorrow "
        "and my mother planted new flowers today."
    ),
    system_prompt=(
        "You are GharConnect, a family connection assistant. "
        "Identify important family updates and suggest "
        "meaningful conversation starters. "
        "Do not invent information."
    )
)

print(response)
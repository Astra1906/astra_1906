from backend.services.tts_service import TTSService

tts = TTSService()

output = tts.synthesize(
    text=(
        "ज़रूर! मैं आर्यन से बात करने के लिए "
        "आपकी सुविधा के अनुसार सही समय ढूंढने "
        "में मदद कर सकती हूँ।"
    ),
    output_path="outputs/hindi_response.wav",
    language_code="hi-IN",
    speaker="simran_hi_conversation"
)

print("Audio generated successfully:", output)
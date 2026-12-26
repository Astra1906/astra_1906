"""One paid, standalone Sarvam native-function-call probe; no app or database needed.

Set GHARCONNECT_RUN_PAID_TOOL_DIAGNOSTIC=1 to opt in. Uses only a synthetic tool.
"""
import inspect
import os
import re
import sys

from sarvamai import SarvamAI
from backend.config import SARVAM_API_KEY, SARVAM_LLM_MODEL


TOOL = {
    "type": "function",
    "function": {
        "name": "get_synthetic_status",
        "description": "Return a harmless synthetic status value.",
        "parameters": {
            "type": "object",
            "properties": {"label": {"type": "string"}},
            "required": ["label"],
            "additionalProperties": False,
        },
    },
}


def safe_message(exc: Exception) -> str:
    message = " ".join(str(exc).split())
    if SARVAM_API_KEY:
        message = message.replace(SARVAM_API_KEY, "[redacted]")
    message = re.sub(r"(?i)(api[_ -]?subscription[_ -]?key|authorization|bearer)\s*[:=]?\s*[^ ,;]+", r"\1=[redacted]", message)
    message = re.sub(r"sk-[A-Za-z0-9_-]{8,}", "[redacted]", message)
    message = re.sub(r"https?://\S+", "[provider-url]", message)
    return message[:500] or "<empty error message>"


def main() -> int:
    if os.getenv("GHARCONNECT_RUN_PAID_TOOL_DIAGNOSTIC") != "1":
        print("Refusing paid Sarvam request. Set GHARCONNECT_RUN_PAID_TOOL_DIAGNOSTIC=1 to opt in.", file=sys.stderr)
        return 2
    if not SARVAM_API_KEY:
        print("SARVAM_API_KEY is not configured.", file=sys.stderr)
        return 2

    client = SarvamAI(api_subscription_key=SARVAM_API_KEY)
    method = client.chat.completions_v2
    request = {
        "model": SARVAM_LLM_MODEL,
        "messages": [
            {"role": "system", "content": "Call the supplied harmless synthetic tool exactly once."},
            {"role": "user", "content": "Return the synthetic status for label demo."},
        ],
        "tools": [TOOL],
        "tool_choice": "required",
        "parallel_tool_calls": False,
        "max_tokens": 120,
    }
    print(f"SDK method signature: {inspect.signature(method)}")
    print(f"Model: {request['model']}; tool_choice={request['tool_choice']!r}")
    print(f"Synthetic tools payload: {request['tools']!r}")
    try:
        response = method(**request)
        message = response.choices[0].message
        calls = getattr(message, "tool_calls", None) or []
        print(f"Response content present: {bool(message.content)}; native tool-call count: {len(calls)}")
        if calls:
            call = calls[0].model_dump() if hasattr(calls[0], "model_dump") else calls[0]
            print(f"Native tool name: {call.get('function', {}).get('name')!r}")
            print(f"Native tool arguments: {call.get('function', {}).get('arguments')!r}")
            return 0
        print("Native tool call was not returned; no tool was executed.", file=sys.stderr)
        return 1
    except Exception as exc:
        response = getattr(exc, "response", None)
        status = getattr(exc, "status_code", None) or getattr(response, "status_code", None)
        print(f"Native tool request failed: exception_type={type(exc).__name__}; status_code={status}; message={safe_message(exc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

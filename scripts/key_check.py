import os
import sys

import anthropic

key = os.environ.get("ANTHROPIC_API_KEY")
if not key:
    sys.exit("ANTHROPIC_API_KEY is not set in this terminal.")
print(f"key found: starts with {key[:7]}, {len(key)} characters")      # never print the full key

model = os.environ.get("HARNESS_LLM_MODEL", "claude-haiku-5-5")
client = anthropic.Anthropic(timeout=15, max_retries=0)

try:
    msg = client.messages.create(
        model=model, max_tokens=20,
        messages=[{"role": "user", "content": "Reply with the single word: ok"}],
    )
except anthropic.AuthenticationError:
    sys.exit("Rejected key (401). Re-copy it from the console, with no spaces or quotes inside.")
except anthropic.NotFoundError:
    sys.exit(f"Model '{model}' not found. Check the docs for current model names, then set "
             f"$env:HARNESS_LLM_MODEL to one of them.")
except anthropic.PermissionDeniedError:
    sys.exit("Key is valid but not allowed to use this model (403).")
except anthropic.RateLimitError:
    sys.exit("Rate limited (429). Wait a minute and retry.")
except anthropic.BadRequestError as e:
    sys.exit(f"Bad request, often a credit-balance problem: {e}")
except anthropic.APIConnectionError as e:
    sys.exit(f"Could not reach the API (network, proxy, or firewall): {e}")

print("model said:", msg.content[0].text)
print(f"tokens: {msg.usage.input_tokens} in, {msg.usage.output_tokens} out")
print("key and model work")
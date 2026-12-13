"""Low-latency OpenAI text suggestions for Lybra."""

import os

from openai import OpenAI


SUGGESTION_MODEL = os.environ.get("OPENAI_SUGGESTION_MODEL", "").strip() or "gpt-6-luna"


class OpenAISuggestionClient:
    def __init__(self, client_factory=None, model=None):
        self.client_factory = client_factory or OpenAI
        self.model = model or SUGGESTION_MODEL

    def generate(self, api_key, system_prompt, conversation_context):
        api_key = (api_key or "").strip()
        if not api_key:
            raise RuntimeError("OpenAI API key is missing. Add it in Settings.")
        if not conversation_context or not conversation_context.strip():
            raise RuntimeError("There is no PARTNER transcript to send to OpenAI.")

        client = self.client_factory(
            api_key=api_key,
            timeout=45.0,
            max_retries=0,
        )
        result = client.responses.create(
            model=self.model,
            input=[
                {"role": "developer", "content": system_prompt},
                {"role": "user", "content": conversation_context},
            ],
            reasoning={"effort": "low"},
            max_output_tokens=600,
        )
        suggestion = (getattr(result, "output_text", "") or "").strip()
        if not suggestion:
            raise RuntimeError("OpenAI returned an empty suggestion.")
        return suggestion

"""Claude Messages API client for Lybra reply suggestions."""

import os


SUGGESTION_MODEL = (
    os.environ.get("CLAUDE_SUGGESTION_MODEL", "").strip() or "claude-haiku-5-5"
)


class ClaudeSuggestionClient:
    def __init__(self, client_factory=None, model=None):
        self.client_factory = client_factory
        self.model = model or SUGGESTION_MODEL

    def generate(self, api_key, system_prompt, conversation_context):
        api_key = (api_key or "").strip()
        if not api_key:
            raise RuntimeError("Claude API key is missing. Add it in Settings.")
        if not conversation_context or not conversation_context.strip():
            raise RuntimeError("There is no PARTNER transcript to send to Claude.")

        client_factory = self.client_factory
        if client_factory is None:
            try:
                from anthropic import Anthropic
            except ImportError as exc:
                raise RuntimeError(
                    "Claude support is unavailable. Install dependencies with: "
                    "pip install -r requirements.txt."
                ) from exc
            client_factory = Anthropic

        client = client_factory(
            api_key=api_key,
            timeout=45.0,
            max_retries=0,
        )
        result = client.messages.create(
            model=self.model,
            max_tokens=600,
            system=system_prompt,
            messages=[{"role": "user", "content": conversation_context}],
        )
        suggestion = "\n".join(
            block.text
            for block in result.content
            if getattr(block, "type", "") == "text" and getattr(block, "text", "")
        ).strip()
        if not suggestion:
            raise RuntimeError("Claude returned an empty suggestion.")
        return suggestion

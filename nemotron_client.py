"""Text generation client for NVIDIA Nemotron reply suggestions."""

import os
import re
import time

from openai import OpenAI


NEMOTRON_BASE_URL = os.environ.get(
    "NEMOTRON_BASE_URL",
    "https://integrate.api.nvidia.com/v1",
).rstrip("/")
NEMOTRON_MODEL = os.environ.get(
    "NEMOTRON_MODEL",
    "nvidia/nemotron-3.5-bolt-e4b",
)
NEMOTRON_FALLBACK_MODEL = os.environ.get(
    "NEMOTRON_FALLBACK_MODEL",
    "nvidia/nemotron-3.5-lightning-30b-a3b",
).strip()
DEGRADED_ERROR_MARKER = "degraded function cannot be invoked"


class NemotronClient:
    """Calls the text-only Nemotron endpoint, independent of Whisper ASR."""

    def __init__(self, client_factory=None, base_url=None, model=None):
        self.client_factory = client_factory or OpenAI
        self.base_url = (base_url or NEMOTRON_BASE_URL).rstrip("/")
        self.model = model or NEMOTRON_MODEL
        self.fallback_model = NEMOTRON_FALLBACK_MODEL

    def generate(self, api_key, system_prompt, conversation_context):
        suggestion, _ = self.generate_with_model(
            api_key,
            system_prompt,
            conversation_context,
        )
        return suggestion

    def generate_with_model(self, api_key, system_prompt, conversation_context):
        api_key = (api_key or "").strip()
        if not api_key:
            raise RuntimeError("Nemotron API key is missing. Add it in Nemotron Settings.")
        if not conversation_context or not conversation_context.strip():
            raise RuntimeError("There is no PARTNER transcript to send to Nemotron.")

        client = self.client_factory(
            api_key=api_key,
            base_url=self.base_url,
            timeout=45.0,
            max_retries=0,
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": conversation_context},
        ]

        try:
            result = self._create_with_degraded_retry(client, self.model, messages)
            return self._extract_suggestion(result), self.model
        except Exception as primary_error:
            if not self._is_degraded_error(primary_error):
                raise

            fallback_model = self.fallback_model
            if not fallback_model or fallback_model == self.model:
                raise RuntimeError(
                    f"Nemotron model {self.model} is temporarily unavailable because its "
                    f"NVIDIA function is DEGRADED. Configure NEMOTRON_FALLBACK_MODEL or "
                    f"retry later. Details: {primary_error}"
                ) from primary_error

            try:
                result = self._create_with_degraded_retry(client, fallback_model, messages)
            except Exception as fallback_error:
                raise RuntimeError(
                    f"Nemotron model {self.model} is DEGRADED and fallback model "
                    f"{fallback_model} also failed: {fallback_error}"
                ) from fallback_error

            return self._extract_suggestion(result), fallback_model

    @staticmethod
    def _is_degraded_error(error):
        status_code = getattr(error, "status_code", None)
        if status_code not in (None, 400):
            return False

        details = [str(error)]
        body = getattr(error, "body", None)
        if body is not None:
            details.append(str(body))
        return DEGRADED_ERROR_MARKER in " ".join(details).lower()

    @classmethod
    def _create_with_degraded_retry(cls, client, model, messages):
        for attempt in range(2):
            try:
                return client.chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=0.2,
                    max_tokens=600,
                    extra_body={"chat_template_kwargs": {"enable_thinking": False}},
                )
            except Exception as exc:
                if not cls._is_degraded_error(exc) or attempt == 1:
                    raise
                time.sleep(1.0)

    @staticmethod
    def _extract_suggestion(result):
        message = result.choices[0].message
        content = message.content or ""
        if isinstance(content, list):
            content = "\n".join(
                part.get("text", "") if isinstance(part, dict) else getattr(part, "text", "")
                for part in content
            )
        suggestion = str(content).strip()
        if "</think>" in suggestion:
            suggestion = suggestion.rsplit("</think>", 1)[-1].strip()
        suggestion = re.sub(r"<think>.*?</think>", "", suggestion, flags=re.DOTALL).strip()
        if not suggestion:
            raise RuntimeError("Nemotron returned an empty suggestion.")
        return suggestion

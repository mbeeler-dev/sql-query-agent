"""The language model behind the agent.

The agent only depends on the small LLM interface below, so the model provider
can be swapped (Claude, OpenAI, a local model) without touching the agent loop.
Tests use ScriptedLLM, which returns canned answers and needs no API key.
"""

from __future__ import annotations

import json
import os
import re


class LLM:
    def complete(self, system: str, prompt: str) -> str:
        raise NotImplementedError

    def complete_json(self, system: str, prompt: str) -> dict:
        """Ask for JSON and parse it, tolerating ```json fences around it."""
        text = self.complete(system, prompt)
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise ValueError(f"Model did not return JSON: {text[:200]}")
        return json.loads(match.group(0))


class ClaudeLLM(LLM):
    """Uses Anthropic's Claude through the official SDK (pip install anthropic)."""

    def __init__(self, model: str | None = None, max_tokens: int = 1024):
        import anthropic  # imported here so tests do not need the package

        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("Set the ANTHROPIC_API_KEY environment variable first.")
        self.client = anthropic.Anthropic()
        self.model = model or os.environ.get("SQL_AGENT_MODEL", "claude-sonnet-5-5")
        self.max_tokens = max_tokens

    def complete(self, system: str, prompt: str) -> str:
        response = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            temperature=0,  # we want consistent, repeatable SQL
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(block.text for block in response.content if block.type == "text")


class ScriptedLLM(LLM):
    """Returns pre-written answers in order. Used for tests and offline demos."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts = []

    def complete(self, system: str, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.answers:
            raise RuntimeError("ScriptedLLM ran out of answers.")
        answer = self.answers.pop(0)
        return answer if isinstance(answer, str) else json.dumps(answer)

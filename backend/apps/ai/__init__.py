from django.conf import settings

from apps.ai.provider import AIProvider


def get_ai() -> AIProvider:
    if settings.AI_PROVIDER == "claude":
        from apps.ai.claude import ClaudeAI

        return ClaudeAI()
    from apps.ai.fake import FakeAI

    return FakeAI()

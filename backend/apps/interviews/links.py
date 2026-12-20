from django.core import signing

from apps.interviews.models import Interview

SALT = "interview-link"


def link_token(interview: Interview) -> str:
    """A participant's private link. Not stored: it is signed, and checked by signature."""
    return signing.Signer(salt=SALT).sign(str(interview.id)).replace(":", ".")


def interview_from_token(token: str) -> Interview | None:
    try:
        interview_id = signing.Signer(salt=SALT).unsign(token.replace(".", ":"))
    except signing.BadSignature:
        return None
    found: Interview | None = (
        Interview.unscoped.select_related("study", "organization", "version")
        .filter(id=interview_id)
        .first()
    )
    return found

"""Evidence for an operator-linked improvement."""

from pydantic import AwareDatetime

from code_factory.evals.models import Frozen


class LinkedFailure(Frozen):
    """An operator-linked negative scorer answer, without the session payload."""

    repository: str
    scorer: str
    session_id: str
    at: AwareDatetime
    evidence: str

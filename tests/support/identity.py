from datetime import UTC, datetime
from typing import Any

from pycraftcore.jwt import InvalidTokenException, TokenClaims
from pycraftcore.oidc import ResourceServerSettings

TOKEN: str = "test"
SIGNED_IN: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
ROLE: str = "tool:use"


class AcceptingTokens:
    def __init__(self, roles: frozenset[str] = frozenset({ROLE})) -> None:
        self._roles = roles

    @classmethod
    def of(cls, settings: ResourceServerSettings, http: Any) -> AcceptingTokens:
        return cls()

    async def verify(self, token: str) -> TokenClaims:
        if token != TOKEN:
            raise InvalidTokenException("the token is not valid")
        return TokenClaims(
            subject="a1b2", issued_at=datetime.now(UTC), username="you", roles=self._roles
        )


class RoleLessTokens(AcceptingTokens):
    @classmethod
    def of(cls, settings: ResourceServerSettings, http: Any) -> AcceptingTokens:
        return cls(frozenset())

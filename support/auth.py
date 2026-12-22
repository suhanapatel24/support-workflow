"""Tokens come from the environment as token:user:role, comma separated."""
import secrets
from dataclasses import dataclass

ROLES = {"customer", "approver"}


@dataclass(frozen=True)
class Principal:
    user: str
    role: str


def parse_tokens(text: str) -> dict[str, Principal]:
    tokens = {}
    for entry in filter(None, (part.strip() for part in text.split(","))):
        token, user, role = entry.split(":")
        if len(token) < 16 or role not in ROLES or not user:
            raise ValueError("Each token needs 16+ characters, a user and a role of customer or approver")
        tokens[token] = Principal(user, role)
    if not tokens:
        raise ValueError("API_TOKENS is empty")
    return tokens


def find(tokens: dict[str, Principal], given: str) -> Principal | None:
    found = None
    for token, principal in tokens.items():  # compare all, so timing does not reveal which matched
        if secrets.compare_digest(token.encode(), given.encode()):
            found = principal
    return found

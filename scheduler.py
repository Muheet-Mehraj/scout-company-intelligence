"""Only the pinned GitHub Actions workflow can start and monitor jobs."""

import jwt

ISSUER = "https://token.actions.githubusercontent.com"
KEYS = jwt.PyJWKClient(ISSUER + "/.well-known/jwks", timeout=5)
REPO = "Muheet-Mehraj/scout-company-intelligence"
AUDIENCE = "https://scout-lh2.onrender.com"


def trusted(claims):
    return (
        claims.get("repository_id") == "1516790554"
        and claims.get("repository_owner_id") == "128281817"
        and claims.get("repository") == REPO
        and claims.get("ref") == "refs/heads/main"
        and claims.get("workflow_ref")
        == REPO + "/.github/workflows/run.yml@refs/heads/main"
        and claims.get("event_name") in {"schedule", "workflow_dispatch", "push"}
    )


def authorized(token):
    try:
        key = KEYS.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={"require": ["exp", "iat", "sub"]},
        )
        return trusted(claims)
    except (jwt.PyJWTError, ValueError, TypeError):
        return False

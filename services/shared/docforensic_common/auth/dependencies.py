"""FastAPI dependency callables for JWT authentication.

Usage in a service::

    from docforensic_common.auth.dependencies import get_current_user, require_role

    @router.get("/me")
    async def me(user: dict = Depends(get_current_user)):
        return user

    @router.get("/admin-only")
    async def admin(user: dict = Depends(require_role("admin"))):
        return user

NOTE: ``get_current_user`` returns the *decoded JWT payload* (a dict),
**not** a DB model.  Each service can do its own DB look-up if needed.
"""

from __future__ import annotations

from typing import Callable

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer

from docforensic_common.auth.jwt import decode_token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def _get_secret(request: Request) -> tuple[str, str]:
    """Read JWT secret & algorithm from ``request.app.state``.

    Each service must set these at startup::

        app.state.jwt_secret_key = settings.secret_key
        app.state.jwt_algorithm  = settings.algorithm
    """
    secret_key: str = getattr(request.app.state, "jwt_secret_key", "")
    algorithm: str = getattr(request.app.state, "jwt_algorithm", "HS256")
    if not secret_key:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="JWT secret key not configured on app.state",
        )
    return secret_key, algorithm


async def get_current_user(
    request: Request,
    token: str = Depends(oauth2_scheme),
) -> dict:
    """Decode the Bearer JWT and return its payload dict.

    Raises 401 on expired / invalid / wrong-type tokens.
    """
    secret_key, algorithm = _get_secret(request)
    try:
        payload = decode_token(
            token,
            secret_key=secret_key,
            algorithm=algorithm,
            expected_token_type="access",
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Provide ``email`` as a convenience alias for ``sub`` so services can use
    # either ``current_user["email"]`` or ``current_user["sub"]``.
    if "sub" in payload and "email" not in payload:
        payload["email"] = payload["sub"]

    return payload


def require_role(*roles: str) -> Callable:
    """Return a dependency that checks the JWT payload ``role`` field.

    Usage::

        @router.get("/admin", dependencies=[Depends(require_role("admin", "super_admin"))])
        async def admin_endpoint(): ...
    """

    async def _role_checker(user: dict = Depends(get_current_user)) -> dict:
        user_role = user.get("role", "")
        if user_role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user_role}' not in {roles}",
            )
        return user

    return _role_checker

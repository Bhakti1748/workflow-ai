import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import httpx
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError

bearer_scheme = HTTPBearer(auto_error=False)

ALLOWED_ASYMMETRIC_ALGS = ("ES256", "RS256")
JWKS_CACHE_TTL_SECONDS = 3600


@dataclass(frozen=True)
class AuthenticatedUser:
    id: str
    email: Optional[str] = None
    role: str = "authenticated"
    access_token: str = ""


class _JWKSCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._keys: List[Dict[str, Any]] = []
        self._expires_at: float = 0.0
        self._jwks_url: Optional[str] = None

    def get_keys(self, jwks_url: str, force_refresh: bool = False) -> List[Dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            if (
                not force_refresh
                and self._jwks_url == jwks_url
                and self._keys
                and now < self._expires_at
            ):
                return list(self._keys)

        try:
            response = httpx.get(jwks_url, timeout=5.0)
            response.raise_for_status()
            payload = response.json()
            keys = payload.get("keys", [])
            if not isinstance(keys, list):
                raise ValueError("Invalid JWKS payload structure.")
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Unable to fetch Supabase JWKS signing keys: {exc}",
            ) from exc

        with self._lock:
            self._keys = keys
            self._jwks_url = jwks_url
            self._expires_at = time.monotonic() + JWKS_CACHE_TTL_SECONDS
            return list(self._keys)


_jwks_cache = _JWKSCache()


def _get_supabase_url() -> str:
    return os.getenv("SUPABASE_URL", "").strip().rstrip("/")


def _get_jwks_url() -> str:
    explicit = os.getenv("SUPABASE_JWKS_URL", "").strip()
    if explicit:
        return explicit
    supabase_url = _get_supabase_url()
    if not supabase_url:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="SUPABASE_URL is not configured on the backend.",
        )
    return f"{supabase_url}/auth/v1/.well-known/jwks.json"


def _get_expected_issuer() -> Optional[str]:
    explicit = os.getenv("SUPABASE_JWT_ISSUER", "").strip()
    if explicit:
        return explicit
    supabase_url = _get_supabase_url()
    return f"{supabase_url}/auth/v1" if supabase_url else None


def _jwk_to_public_key(jwk_dict: Dict[str, Any], alg: str):
    jwk_json = json.dumps(jwk_dict)
    if alg.startswith("ES"):
        return jwt.algorithms.ECAlgorithm.from_jwk(jwk_json)
    if alg.startswith("RS"):
        return jwt.algorithms.RSAAlgorithm.from_jwk(jwk_json)
    raise ValueError(f"Unsupported JWK algorithm: {alg}")


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def verify_supabase_token(token: str) -> AuthenticatedUser:
    if not token or not token.strip():
        raise _unauthorized("Missing bearer token.")

    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise _unauthorized(f"Malformed JWT header: {exc}") from exc

    alg = header.get("alg")
    kid = header.get("kid")

    expected_issuer = _get_expected_issuer()
    expected_audience = os.getenv("SUPABASE_JWT_AUD", "authenticated").strip()
    decode_options = {
        "require": ["exp", "sub"],
        "verify_exp": True,
        "verify_nbf": True,
        "verify_aud": bool(expected_audience),
        "verify_iss": bool(expected_issuer),
    }

    if alg in ALLOWED_ASYMMETRIC_ALGS:
        if not kid:
            raise _unauthorized("JWT header missing key identifier (kid).")

        jwks_url = _get_jwks_url()
        keys = _jwks_cache.get_keys(jwks_url)
        matching_jwk = next((k for k in keys if k.get("kid") == kid), None)

        if matching_jwk is None:
            keys = _jwks_cache.get_keys(jwks_url, force_refresh=True)
            matching_jwk = next((k for k in keys if k.get("kid") == kid), None)

        if matching_jwk is None:
            raise _unauthorized("Signing key not found in project JWKS.")

        try:
            public_key = _jwk_to_public_key(matching_jwk, alg)
            claims = jwt.decode(
                token,
                key=public_key,
                algorithms=[alg],
                audience=expected_audience or None,
                issuer=expected_issuer,
                options=decode_options,
            )
        except InvalidTokenError as exc:
            raise _unauthorized(f"Invalid or expired authentication token: {exc}") from exc
    elif alg == "HS256":
        jwt_secret = os.getenv("SUPABASE_JWT_SECRET", "").strip()
        if not jwt_secret:
            raise _unauthorized("Unsupported token signing algorithm.")
        try:
            claims = jwt.decode(
                token,
                key=jwt_secret,
                algorithms=["HS256"],
                audience=expected_audience or None,
                issuer=expected_issuer,
                options=decode_options,
            )
        except InvalidTokenError as exc:
            raise _unauthorized(f"Invalid or expired authentication token: {exc}") from exc
    else:
        raise _unauthorized("Unsupported JWT signing algorithm.")

    raw_sub = claims.get("sub")
    if not raw_sub or not isinstance(raw_sub, str):
        raise _unauthorized("Token missing subject identifier.")

    try:
        verified_user_id = str(uuid.UUID(raw_sub))
    except ValueError as exc:
        raise _unauthorized("Token subject is not a valid UUID.") from exc

    return AuthenticatedUser(
        id=verified_user_id,
        email=claims.get("email"),
        role=str(claims.get("role") or "authenticated"),
        access_token=token,
    )


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Authentication required. Provide a valid Bearer token.")
    return verify_supabase_token(credentials.credentials)


def get_current_user_id(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> str:
    return current_user.id

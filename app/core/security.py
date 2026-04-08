from __future__ import annotations

# Spring JWT 검증
# Header 방식: Authorization: Bearer <eyJ...>
# Spring의 secret값과 동일해야 함
import base64
import logging
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from app.core.config import settings

# Bearer Token 스키마 (Authorization: Bearer <token>)
security_scheme = HTTPBearer()
logger = logging.getLogger(__name__)


# JWT secret이 비어 있거나 잘못된 형식이면 인증 전에 즉시 실패한다.
def _resolve_jwt_secret() -> str | bytes:
    secret = (settings.JWT_SECRET_KEY or "").strip()
    if not secret:
        logger.error("JWT secret is missing")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="JWT secret configuration is missing",
        )

    if not settings.JWT_SECRET_IS_BASE64:
        return secret
    try:
        return base64.b64decode(secret, validate=True)
    except Exception as exc:
        logger.error("JWT_SECRET_IS_BASE64=true but secret is not valid Base64")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="JWT secret configuration is invalid",
        ) from exc

def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security_scheme)):
    """
    Spring Boot에서 발급한 JWT 토큰을 검증하고 유저 정보를 반환합니다.
    Header 방식: Authorization: Bearer <eyJ...>
    """
    token = credentials.credentials
    
    try:
        secret = _resolve_jwt_secret()
        payload = jwt.decode(
            token,
            secret,
            algorithms=settings.JWT_ALGORITHMS
        )
        
        # Spring 토큰의 payload 구조에 맞춰 수정 (sub: email/id, role 등)
        user_id = payload.get("sub") 
        role = payload.get("role")

        if user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token payload: 'sub' is missing",
            )
            
        return {"id": user_id, "role": role}

    except JWTError as exc:
        logger.warning("JWT validation failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
        )

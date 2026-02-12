# Spring JWT 검증
# Header 방식: Authorization: Bearer <eyJ...>
# Spring의 secret값과 동일해야 함
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from app.core.config import settings

# Bearer Token 스키마 (Authorization: Bearer <token>)
security_scheme = HTTPBearer()

def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security_scheme)):
    """
    Spring Boot에서 발급한 JWT 토큰을 검증하고 유저 정보를 반환합니다.
    Header 방식: Authorization: Bearer <eyJ...>
    """
    token = credentials.credentials
    
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM]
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

    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
        )
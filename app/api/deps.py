from collections.abc import Generator

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.security import decode_access_token
from app.models.enums import UserRole
from app.models.user import User
from app.services import demo

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def _demo_visit(request: Request) -> str | None:
    """La visita a la demo a la que pertenece el token, si es de una."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    try:
        return decode_access_token(token).get("demo")
    except jwt.PyJWTError:
        return None


def get_db(request: Request) -> Generator[Session, None, None]:
    visit = _demo_visit(request)
    db = demo.open_session(visit) if visit else SessionLocal()
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="La visita a la demo vencio",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)
) -> User:
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales invalidas o expiradas",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_access_token(token)
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise credentials_exc from None

    user = db.get(User, user_id)
    if user is None:
        raise credentials_exc
    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Se requiere rol ADMIN",
        )
    return current_user


def require_company_user(current_user: User = Depends(get_current_user)) -> User:
    """Usuario COMPANY con empresa asociada (excluye al ADMIN, que no tiene)."""
    if current_user.role != UserRole.COMPANY or current_user.company_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Se requiere un usuario empresa",
        )
    return current_user

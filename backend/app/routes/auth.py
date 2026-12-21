from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.db.models import Login, User
from app.db.session import DB

router = APIRouter()
hasher = PasswordHasher()
# Verify a hash even for an unknown username so login takes comparable time.
unknown_user_hash = hasher.hash(token_urlsafe())
SessionCookie = Annotated[str | None, Cookie(alias="polaris_session")]


class Account(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,40}$")
    password: SecretStr = Field(min_length=10, max_length=128)


def digest(value: str):
    return sha256(value.encode()).hexdigest()


def current_user(db: DB, token: SessionCookie = None) -> User:
    user = db.scalar(select(User).join(Login).where(
        Login.digest == digest(token or ""), Login.expires > func.now()
    ))
    if user is None:
        raise HTTPException(401, "Sign in to your workspace.")
    return user


Owner = Annotated[User, Depends(current_user)]


def sign_in(db, response, user):
    token = token_urlsafe(32)
    db.add(Login(digest=digest(token), owner=user.id, expires=datetime.now(timezone.utc) + timedelta(hours=12)))
    db.commit()
    response.set_cookie("polaris_session", token, max_age=43200, httponly=True, samesite="strict",
                        secure=settings.web_origin.startswith("https://"), path="/api/v1")
    return {"username": user.username}


@router.get("/access")
def access():
    return {"registration": settings.allow_registration}


@router.post("/register")
def register(data: Account, db: DB, response: Response):
    if not settings.allow_registration:
        raise HTTPException(403, "Registration is closed. Ask your administrator for an account.")
    user = User(username=data.username.lower(), password_hash=hasher.hash(data.password.get_secret_value()))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "That username is taken.") from None
    return sign_in(db, response, user)


@router.post("/login")
def login(data: Account, db: DB, response: Response):
    user = db.scalar(select(User).where(User.username == data.username.lower()))
    try:
        hasher.verify(user.password_hash if user else unknown_user_hash, data.password.get_secret_value())
    except VerifyMismatchError:
        raise HTTPException(401, "Check your username and password.") from None
    if not user:
        raise HTTPException(401, "Check your username and password.")
    return sign_in(db, response, user)


@router.post("/logout")
def logout(db: DB, response: Response, token: SessionCookie = None):
    db.execute(delete(Login).where(Login.digest == digest(token or "")))
    db.commit()
    response.delete_cookie("polaris_session", path="/api/v1")
    return {"signed_out": True}

from typing import Annotated

from fastapi import Depends
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import settings

engine = create_engine(settings.database_url.get_secret_value(), pool_pre_ping=True, hide_parameters=True)


def get_db():
    with Session(engine, expire_on_commit=False) as db:
        yield db


DB = Annotated[Session, Depends(get_db)]

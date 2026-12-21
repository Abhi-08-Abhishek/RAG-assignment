from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CheckedText(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    @field_validator("text", "question", check_fields=False)
    @classmethod
    def safe_text(cls, value: str):
        if "\x00" in value:
            raise ValueError("Invalid text.")
        return value


class Note(CheckedText):
    text: str = Field(min_length=1, max_length=400)


class Question(CheckedText):
    question: str = Field(min_length=1, max_length=1000)
    image_page: int | None = Field(default=None, ge=1, le=80, strict=True)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    verdict: Literal["good", "poor"]
    expected_page: int | None = Field(default=None, ge=1, le=80, strict=True)
    note: str = Field(default="", max_length=800, pattern=r"^[^\x00]*$")

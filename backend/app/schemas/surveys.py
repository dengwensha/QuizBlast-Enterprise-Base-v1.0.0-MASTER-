"""Survey draft input uses the proven single-question Poll validation."""
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.polls import PollCreate


class SurveyCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=160)
    questions: list[PollCreate] = Field(min_length=1, max_length=100)

    @field_validator('title')
    @classmethod
    def validate_title(cls, value):
        if not value.strip():
            raise ValueError('survey_title_empty')
        return value.strip()

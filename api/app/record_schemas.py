import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RecordDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    client_request_id: uuid.UUID
    operation: Literal["create", "update", "link", "delete"] = "create"
    expected_trip_revision: int = Field(ge=1)
    record_id: uuid.UUID | None = None
    expected_revision: int | None = Field(default=None, ge=1)
    stop_id: uuid.UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=160)
    body: str | None = Field(default=None, max_length=8000)
    occurred_on: date | None = None
    time_precision: Literal["date", "minute"] = "date"
    local_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    mark_city_visited: bool = False

    @model_validator(mode="after")
    def validate_operation(self):
        if self.operation != "create" and (not self.record_id or not self.expected_revision):
            raise ValueError("操作现有记录须提供记录ID与当前版本。")
        if self.operation == "create" and (self.record_id or self.expected_revision):
            raise ValueError("新记录不能提供旧记录ID或版本。")
        if self.operation in {"create", "update"}:
            if not self.title or self.occurred_on is None:
                raise ValueError("请填写标题和实际发生日期。")
            if (self.time_precision == "minute") != (self.local_time is not None):
                raise ValueError("记得具体时间时须填写时间；仅记日期时不填写时间。")
        elif self.stop_id or self.title or self.body or self.occurred_on or self.local_time:
            raise ValueError("关联或删除不同时修改记录内容。")
        return self


class RecordConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: RecordDraft
    confirmation_token: str = Field(min_length=20, max_length=300)


class RecordOut(BaseModel):
    id: uuid.UUID
    trip_id: uuid.UUID | None
    trip_revision: int | None
    city_adcode: str
    title: str
    body: str | None
    occurred_on: date
    occurred_at: datetime | None
    time_precision: str
    timezone: str
    local_time: str | None
    provenance: str
    revision: int
    place_id: uuid.UUID | None
    place: dict | None
    media_count: int
    updated_at: datetime


class RecordList(BaseModel):
    items: list[RecordOut]
    total: int
    limit: int
    offset: int


class RecordPreview(BaseModel):
    operation: str
    trip_id: uuid.UUID
    trip_title: str
    city_name: str
    title: str
    body: str | None
    occurred_on: date
    local_time: str | None
    time_precision: str
    timezone: str
    place: dict | None
    city_will_be_added: bool
    media_count: int
    saved_story_policy: str
    confirmation_token: str
    expires_at: datetime


class RecordResult(BaseModel):
    status: Literal["created", "updated", "linked", "deleted", "existing"]
    record_id: uuid.UUID
    record: RecordOut | None = None

"""站内提醒接口模型：只接受业务字段，受众二选一。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=5000)
    category: Literal["reminder", "study", "meeting", "material", "other"] = "reminder"
    org_unit_id: str | None = Field(None, max_length=36)
    recipient_id: str | None = Field(None, max_length=36)

    @model_validator(mode="after")
    def audience(self) -> "SendRequest":
        if self.org_unit_id and self.recipient_id:
            raise ValueError("组织受众与个人受众只能选择一种")
        return self

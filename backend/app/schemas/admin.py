"""系统管理员创建账号的输入与输出契约。"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.models.user import UserRole
from app.schemas.auth import UserInfo


class AccountCreateRequest(BaseModel):
    """租户从管理员登录态确定，禁止客户端指定租户或启用状态。"""

    model_config = ConfigDict(extra="forbid")

    # 选名册开户且档案已有身份证号时可省略：服务端直接用身份证号作登录账号。
    username: str | None = Field(None, min_length=1, max_length=50, pattern=r"^\S+$")
    name: str = Field(..., min_length=1, max_length=50)
    password: SecretStr = Field(..., min_length=8, max_length=72)
    role: UserRole
    # 系统管理员不属于任何学校组织；其余角色必须绑定有效组织（服务层校验）。
    org_unit_id: str | None = Field(None, min_length=1, max_length=36)
    # 从名册开户：指定既有党员档案后，姓名与所属组织以档案为准，并在同一事务内
    # 回写 member_profiles.user_id，省掉"先建号再关联"的第二步。
    member_id: str | None = Field(None, max_length=36, description="关联既有党员档案（可选）")

    @field_validator("username", "name", "org_unit_id", mode="before")
    @classmethod
    def trim_text(cls, value: Any) -> Any:
        """剔除账号、姓名和组织编号两端空白，不修改密码。"""
        return value.strip() if isinstance(value, str) else value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        """拒绝空白密码和会被 bcrypt 截断的密码。"""
        password = value.get_secret_value()
        if not password.strip():
            raise ValueError("密码不能全部为空白")
        if len(password.encode("utf-8")) > 72:
            raise ValueError("密码的 UTF-8 编码不能超过 72 字节")
        return value


AccountOrgType = Literal["school", "department", "branch"]


class AccountOrgOption(BaseModel):
    """当前租户内可以分配给新账号的有效组织。"""

    id: str
    name: str
    org_type: AccountOrgType


class AccountMemberOption(BaseModel):
    """尚未绑定登录账号的党员档案，作为开户时的人员候选。

    身份证号只回脱敏值，完整号留在服务端用于生成登录账号，不出网。
    """

    id: str
    name: str
    org_name: str
    org_unit_id: str | None
    current_stage: str
    id_card_masked: str | None = None
    # 现任负责人职务（来自组织任职记录）：开户页据此预选角色，
    # 否则书记也会被默认开成普通党员，登录后什么都管不了。
    leader_title: str | None = None
    leader_org_name: str | None = None


class AccountCreated(UserInfo):
    """创建结果仅包含账号信息，不返回密码或密码哈希。"""

    org_name: str


class BulkAccountRow(BaseModel):
    """批量开通的逐行结果：成功、跳过与失败都回具体原因，便于逐条修正。"""

    row_no: int
    name: str = ""
    org: str = ""
    username: str = ""
    role: str = ""
    # 账号角色只表达权限，入党积极分子/发展对象/预备党员由档案阶段区分；
    # 预览与账号列表同口径显示，不能把积极分子说成普通党员。
    member_profile_stage: str = ""
    status: Literal["预检通过", "已创建", "已存在跳过", "失败"]
    detail: str = ""


class BulkAccountReport(BaseModel):
    """整份清单的汇总；dry_run 为真时只做匹配与校验，不建号。"""

    total: int
    created: int
    skipped: int
    failed: int
    dry_run: bool
    rows: list[BulkAccountRow]

"""党员本人档案和提交材料的接口契约。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.member import MemberRosterItem

MaterialCategory = Literal["thought_report", "study_note", "certificate", "other"]
MaterialReviewDecision = Literal["approved", "returned"]


class SelfIntroducer(BaseModel):
    """本人可见的入党介绍人：由支部登记，本人只读，不含审核意见与依据。"""

    title: str
    name: str
    org_name: str
    confirmed_on: str


class PersonalArchive(BaseModel):
    profile: MemberRosterItem | None
    max_upload_size: int
    #: 支部已登记的入党介绍人（最多 2 名，按登记时间取最新）。本人只看姓名与日期。
    introducers: list[SelfIntroducer] = Field(default_factory=list)
    #: 介绍人登记口径说明，供本人理解"为什么自己不能编辑"。
    introducer_notice: str = ""


class SelfStageNode(BaseModel):
    """本人发展时间线上的一个阶段节点；只给阶段、日期和状态，不含办理意见。"""

    stage: str
    label: str
    #: done=已走过；current=当前所处；pending=还没到
    status: Literal["done", "current", "pending"]
    #: 进入该阶段的登记日期；未走到或未登记时为空，不按建档日期或推测日期填充。
    entered_on: str | None = None
    #: 仅在 current 节点给出，便于本人理解"这一步停留了多久"。
    days_in_stage: int | None = None


class SelfMaterialItem(BaseModel):
    """本人可见的一项材料：名称、归属与归档状态，不含正文和审核意见。"""

    code: str
    name: str
    section: str
    section_label: str
    required: bool
    status: str
    status_label: str
    #: self=需本人撰写或提交；organization=由支部登记形成，本人只看进度
    provider: Literal["self", "organization"]
    #: self=本人可查看该项（含内容说明）；progress_only=只显示是否归档
    visibility: Literal["self", "progress_only"]
    document_date: str | None = None


class SelfNextStage(BaseModel):
    """下一阶段的时间门槛与材料缺口；只提示，不代表组织已同意办理。"""

    target_stage: str
    target_label: str
    min_period_label: str
    #: 按规则算出的最早可办理日期；锚点缺失时为空，并给出原因。
    earliest_on: str | None = None
    days_remaining: int | None = None
    required_materials: list[str] = Field(default_factory=list)
    missing_materials: list[str] = Field(default_factory=list)
    message: str = ""


class SelfDevelopmentProgress(BaseModel):
    """本人发展进度：阶段时间线 + 材料清单 + 下一阶段门槛。"""

    profile_id: str
    name: str
    org_name: str
    current_stage: str
    current_stage_label: str
    stage_joined_on: str
    days_in_stage: int
    stages: list[SelfStageNode] = Field(default_factory=list)
    materials: list[SelfMaterialItem] = Field(default_factory=list)
    next_stage: SelfNextStage | None = None
    archived_count: int = 0
    missing_count: int = 0
    total_count: int = 0
    notice: str = ""


class AccountLinkRequest(BaseModel):
    """本人档案关联请求：账号可为党员或申请人，须与档案同组织。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    username: str = Field(min_length=1, max_length=50)


class MaterialSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    category: MaterialCategory
    description: str = Field(default="", max_length=2000)


class PersonalMaterial(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    category: MaterialCategory
    description: str
    file_name: str
    file_size: int
    created_at: datetime
    status: Literal["submitted"] = "submitted"
    #: pending=待支部书记审核；approved=审核通过；returned=已退回。
    review_status: Literal["pending", "approved", "returned"] = "pending"
    review_note: str = ""
    reviewed_at: datetime | None = None
    reviewer_name: str | None = None
    #: 退回后重新提交时指向前一条材料；旧记录和旧审核记录继续保留。
    previous_material_id: str | None = None
    #: 当前查看账号是否已点“完成查阅”；组织材料接收列表据此显示“已查阅”。
    my_viewed_at: datetime | None = None
    #: 材料所有者看到的最近一次组织查阅时间；组织账号也可看到同范围的最近查阅。
    last_viewed_at: datetime | None = None
    #: 已查阅的账号数，只用于“已查阅”摘要，不返回查阅人姓名。
    viewer_count: int = 0


class MaterialReceipt(BaseModel):
    material_id: str
    viewed_at: datetime
    view_count: int


class MaterialReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: MaterialReviewDecision
    opinion: str = Field(default="", max_length=2000)


class MaterialReviewItem(BaseModel):
    id: str
    decision: MaterialReviewDecision
    opinion: str
    reviewer_name: str
    created_at: datetime


class MaterialPrevious(BaseModel):
    id: str
    title: str
    created_at: datetime
    review_status: Literal["pending", "approved", "returned"]
    review_note: str = ""
    reviewed_at: datetime | None = None
    reviewer_name: str | None = None
    reviews: list[MaterialReviewItem] = Field(default_factory=list)


class MaterialReviewHistory(BaseModel):
    material: PersonalMaterial
    reviews: list[MaterialReviewItem] = Field(default_factory=list)
    previous_material: MaterialPrevious | None = None


class MaterialList(BaseModel):
    items: list[PersonalMaterial]
    total: int
    page: int
    page_size: int

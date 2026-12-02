"""活动扫码签到：一场活动一个签到码，签到记录独立存放。

设计约束（重要）：
- **不写入 meeting_records**。会议记录带 revision/review_status，签到若回写会让已审核
  的纪要失效，因此签到只落在独立表，展示时按 meeting_id 聚合。
- 码值全局唯一、6 位、字符集去掉易混字符（0/O/1/I），便于打印与手输。
- 动态性靠 query 参数签名 ``k``（HMAC + 60 秒时间窗），码本身不变，故二维码可复用。
- **事实与裁定分开**：``MeetingSignin`` 只记录"谁在什么时候扫了码"，是机器事实；
  "迟到/请假/补签/缺席"是人的判断，另存 ``MeetingAttendanceMark``，带判定人与理由。
  两张表不互相覆盖，台账按 participant_id 合并后出结论，扫码事实永远可追溯。
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MeetingSigninCode(Base):
    """活动签到码：每场活动一条，可停用或提前结束。"""

    __tablename__ = "meeting_signin_codes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "meeting_id", name="uq_signin_code_meeting"),
        Index("ix_signin_code_value", "code", unique=True),
    )

    meeting_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(12), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class MeetingSignin(Base):
    """一条签到记录；同活动同姓名只保留首次，重复扫码返回首次签到时间。"""

    __tablename__ = "meeting_signins"
    __table_args__ = (
        Index("ix_signin_meeting_time", "tenant_id", "meeting_id", "signed_at"),
        Index("ix_signin_person", "meeting_id", "name"),
        Index("ix_signin_participant", "meeting_id", "participant_id"),
        Index("ix_signin_user", "meeting_id", "user_id"),
    )

    meeting_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(12), nullable=False, default="")
    # 对应 meeting_records.participants[].participant_id；空串表示不在应到名单内的列席
    participant_id: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    # 签到人登录账号：身份唯一事实来源。姓名与 participant_id 都由它反查得出，
    # 前端传什么都不采信，因此「替别人签到」在接口层就做不到。
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    phone_tail: Mapped[str] = mapped_column(String(4), nullable=False, default="")
    org_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    signed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    client_ip: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    device: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="qr")


class MeetingAttendanceMark(Base):
    """人工出勤裁定：迟到、请假、补签、明确缺席。

    扫码只能回答"谁在几点到了"，回答不了"为什么没到""算不算迟到"。这类判断必须有人
    负责，因此单独成表并留下判定人与理由；扫码事实表一律不改写，两者合并后才成台账。

    口径：``manual``（补签）与 ``late``（迟到）都计入实到，``leave``（请假）与
    ``absent``（缺席）不计入；应到人数不因请假而减少，避免出勤率虚高。
    """

    __tablename__ = "meeting_attendance_marks"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "meeting_id", "participant_id", name="uq_attendance_mark"
        ),
        Index("ix_attendance_mark_meeting", "meeting_id", "kind"),
    )

    meeting_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    # 对应 meeting_records.participants[].participant_id，只对名单内人员裁定
    participant_id: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # late/leave/manual/absent
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    marked_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    marked_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


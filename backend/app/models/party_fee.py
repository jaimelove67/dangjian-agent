"""党费缴纳台账。

三条口径（改动前请先读）：

1. **只记实缴，不推算应缴金额。** 党费标准按人员类别与工资档次分档确定，各校执行口径
   不同，把某一档比例写死在代码里等于替组织下结论。系统只回答"这个月谁交了、交了多少"。
2. **缴纳进度按人数算。** 应缴人数 = 在册预备党员 + 正式党员；已缴人数 = 当月有记录的
   人数。学生党员与教工党员一视同仁，金额差异不影响覆盖率。
3. **一人一月一条。** (租户, 档案, 月份) 唯一，重复导入走更新而不是追加，台账不会被
   同一份清单刷成两条。

党费与党员档案分离存放，是因为党费由学校财务/组织部按其账目记账，档案由支部维护，
两者更新节奏不同；此表只冗余姓名与组织名，便于导出与对账，事实仍以 profile_id 为准。
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PartyFeePayment(Base):
    """一条缴纳记录：某人在某个月交了多少钱。"""

    __tablename__ = "party_fee_payments"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "profile_id", "period", name="uq_party_fee_person_period"
        ),
        Index("ix_party_fee_period_org", "tenant_id", "period", "org_unit_id"),
        Index("ix_party_fee_profile", "profile_id", "period"),
    )

    # 对应 member_profiles.id；姓名与组织是导出用的冗余快照，判定一律以 profile_id 为准
    profile_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    member_no: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    org_unit_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    org_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")

    # 缴费月份，固定 "YYYY-MM"；不接受日期，避免同一月出现 1 号和 31 号两条
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    amount: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("0")
    )
    paid_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # import=清单导入，manual=逐条补登；method 是缴纳渠道（现金/微信/银行代扣/其他）
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="import")
    method: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    recorded_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")

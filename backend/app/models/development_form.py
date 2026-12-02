"""学校《培养考察登记表》栏目映射。

**为什么是一张表而不是一段代码**：38 项卷内目录是学校组织部门印发的材料清单，而各校
《入党积极分子、发展对象培养考察登记表》的栏目名称、栏数、合并方式都不一样——同一条
"培养考察记录"在某校是一栏，在另一校拆成"半年考察""年度考察"两栏，有的学校还把
函调材料放在按需栏。把映射写进代码，等于替学校认定表结构，换一所学校就要改代码重发版。

因此系统只存三样东西：**栏目名（照抄学校表头）、该栏目由哪些目录项支撑（按 code）、
以及给填写人的说明**。目录项本身仍以 ``app.rules.archive_checklist`` 为准，映射只做
"材料 → 栏目"的对照，不生成表内容，也不代替组织填写。

三条口径：

1. **只对照，不代填。** 系统告诉你"这一栏由材料 13、14 支撑"，表里的结论仍由培养
   联系人和支部填写。
2. **一份材料可支撑多栏，一栏也可由多份材料支撑**（多对多）。覆盖率按**去重后的目录项**
   计算，不按栏目数算。
3. **按 code 索引，不按名称。** 材料 13 与材料 33 同名"党内外群众意见座谈会记录"，
   按名称映射必然串阶段。

租户级唯一：一所学校一份映射，学校管理员维护，变更留 revision 供并发校验。
"""

from typing import Any

from sqlalchemy import JSON, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DevelopmentFormMapping(Base):
    """一所学校一份登记表映射。"""

    __tablename__ = "development_form_mappings"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_development_form_tenant"),
    )

    # 表名照抄学校表头，例如"入党积极分子、发展对象培养考察登记表"
    form_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    # 发文单位与文号，便于追溯用的是哪一版表
    form_issuer: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # [{"id": "c1", "label": "培养考察记录", "codes": ["m13", "m14"], "note": "按季度填写"}]
    columns: Mapped[Any] = mapped_column(JSON, nullable=False, default=list)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")

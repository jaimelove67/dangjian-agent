"""业务领域划分：智能体路由、知识文档标签和分领域指标共用。"""

from enum import Enum


class Domain(str, Enum):
    POLICY = "policy"
    ORGANIZATION = "organization"
    MEETING = "meeting"
    LEARNING = "learning"
    NOTIFICATION = "notification"
    PLATFORM = "platform"


DOMAIN_LABELS: dict[Domain, str] = {
    Domain.POLICY: "制度政策",
    Domain.ORGANIZATION: "组织与党员",
    Domain.MEETING: "三会一课",
    Domain.LEARNING: "学习教育",
    Domain.NOTIFICATION: "通知提醒",
    Domain.PLATFORM: "平台运维",
}

DOMAIN_HINTS: dict[Domain, str] = {
    Domain.POLICY: "查制度、问流程、找依据",
    Domain.ORGANIZATION: "查党员、组织进度、待办与材料",
    Domain.MEETING: "查会议、起草会议草稿",
    Domain.LEARNING: "报名活动、保存学习笔记",
    Domain.NOTIFICATION: "发送站内提醒、起草通知或公示",
    Domain.PLATFORM: "平台租户、账号、运维与审计",
}



export const DEVELOPMENT_TABS = [
  "节点时间线",
  "材料清单",
  "卷内目录",
  "培养记录",
  "发展程序",
  "阶段流转",
  "流程看板",
];
export const DEVELOPMENT_STEP_GROUPS = [
  "入党申请人",
  "入党积极分子",
  "发展对象",
  "预备党员",
  "正式党员",
];
export const DEVELOPMENT_STEPS = [
  { no: 1, title: "递交入党申请书", group: 0, check: "application" },
  { no: 2, title: "党组织派人谈话", group: 0, check: "talk" },
  { no: 3, title: "确定入党积极分子", group: 0 },
  { no: 4, title: "上级党委备案", group: 1, check: "upper" },
  { no: 5, title: "指定培养联系人", group: 1, check: "contact" },
  { no: 6, title: "培养教育考察", group: 1, check: "cultivation" },
  { no: 7, title: "确定发展对象", group: 1 },
  { no: 8, title: "上级党委备案", group: 2, check: "upper" },
  { no: 9, title: "确定入党介绍人", group: 2, check: "introducer" },
  { no: 10, title: "进行政治审查", group: 2, check: "political" },
  { no: 11, title: "短期集中培训", group: 2, check: "training" },
  { no: 12, title: "支委会审查", group: 2, check: "branch_review" },
  { no: 13, title: "上级党委预审", group: 2, check: "upper_pre_review" },
  { no: 14, title: "填写入党志愿书", group: 2, check: "application_form" },
  { no: 15, title: "支部大会讨论", group: 2, check: "reception_vote" },
  { no: 16, title: "上级党委派人谈话", group: 3, check: "upper_talk" },
  { no: 17, title: "上级党委审批", group: 3, check: "upper" },
  { no: 18, title: "再上一级党委组织部门备案", group: 3, check: "higher_record" },
  { no: 19, title: "编入党支部和党小组", group: 3, check: "party_group" },
  { no: 20, title: "入党宣誓", group: 3, check: "oath" },
  { no: 21, title: "继续教育考察", group: 4, check: "continued" },
  { no: 22, title: "提出转正申请", group: 4, check: "transfer_application" },
  { no: 23, title: "支部大会讨论转正", group: 4, check: "conversion" },
  { no: 24, title: "上级党委审批", group: 4, check: "upper" },
  { no: 25, title: "材料归档", group: 4, check: "archive" },
];
export function addCalendarMonths(value, months) {
  if (!value) return null;
  const [year, month, day] = String(value).slice(0, 10).split("-").map(Number);
  if (!year || !month || !day) return null;
  const target = new Date(year, month - 1 + months, 1);
  const last = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate();
  target.setDate(Math.min(day, last));
  const pad = (value) => String(value).padStart(2, "0");
  return `${target.getFullYear()}-${pad(target.getMonth() + 1)}-${pad(target.getDate())}`;
}
export function dateOnly(value) {
  return value ? String(value).slice(0, 10) : "";
}
export function addCalendarDays(value, days) {
  const text = dateOnly(value);
  if (!text) return null;
  const [year, month, day] = text.split("-").map(Number);
  if (!year || !month || !day) return null;
  const target = new Date(year, month - 1, day + days);
  const pad = (item) => String(item).padStart(2, "0");
  return `${target.getFullYear()}-${pad(target.getMonth() + 1)}-${pad(target.getDate())}`;
}
export function daysUntil(value) {
  const text = dateOnly(value);
  if (!text) return null;
  const [year, month, day] = text.split("-").map(Number);
  if (!year || !month || !day) return null;
  const now = new Date();
  const target = Date.UTC(year, month - 1, day);
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.ceil((target - today) / 86400000);
}
export const VOTE_MEETING_LABELS = {
  reception: "接收预备党员",
  conversion: "预备党员转正",
  disqualification: "取消预备党员资格",
};
export function procedureStatusLabel(group) {
  if (!group?.current) return "未登记";
  if (
    group.current.status === "assigned" &&
    group.current.kind === "party_group"
  )
    return "已编入";
  return (
    {
      assigned: "已指定",
      confirmed: "已确定",
      in_progress: "进行中",
      passed: "已通过",
      failed: "未通过",
      supplement: "待补充",
      draft: "填写中",
      submitted: "已提交",
      reviewed: "已审核",
      completed: "已完成",
      not_passed: "未通过",
      qualified: "按期转正",
      extended: "延长预备期",
      disqualified: "取消预备党员资格",
      recorded: "已备案",
    }[group.current.status] || "待核对"
  );
}
export function procedureTone(group) {
  if (!group?.current) return "blue";
  if (group.current.status === "extended") return "orange";
  if (["failed", "not_passed", "disqualified"].includes(group.current.status))
    return "red";
  if (group.satisfied) return "green";
  return "orange";
}
export const CHECKLIST_MATERIAL_TYPES = {
  m01: "入党申请书",
  m02: "党组织谈话记录",
  m03: "群众评议材料",
  m06: "公示情况报告",
  m07: "上级审批意见",
  m08: "培养考察记录",
  m09: "思想汇报",
  m10: "党课培训证明",
  m15: "公示情况报告",
  m16: "上级审批意见",
  m18: "政治审查材料",
  m20: "党课培训证明",
  m23: "公示情况报告",
  m25: "支部大会决议",
  m27: "上级审批意见",
  m29: "预备期考察记录",
  m30: "思想汇报",
  m31: "党课培训证明",
  m32: "转正申请书",
  m35: "公示情况报告",
  m36: "支部大会决议",
  m38: "上级审批意见",
};

export function checklistMaterialType(item) {
  return CHECKLIST_MATERIAL_TYPES[item.code] || "";
}

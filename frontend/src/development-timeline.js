// 发展党员节点时间线配置。
// 编号口径与《入党积极分子、发展对象培养考察登记表》一致（1 / 2.1 / 2.2 ...），
// 一级编号对应阶段，二级编号对应阶段内的办理节点。
// 只做"已登记事实的显示"，不用材料齐全度或当前阶段倒推历史审批结论。

export const TIMELINE_STAGE_LABELS = [
  "入党申请人",
  "入党积极分子",
  "发展对象",
  "预备党员",
  "正式党员",
];

export const TIMELINE_STAGES = [
  { key: "applicant", label: "入党申请人", short: "申请人" },
  { key: "activist", label: "入党积极分子", short: "积极分子" },
  { key: "candidate", label: "发展对象", short: "发展对象" },
  { key: "probationary", label: "预备党员", short: "预备党员" },
  { key: "member", label: "正式党员", short: "正式党员" },
];

// 阶段既可能以英文键（current_stage）传入，也可能以中文标签传入，两种都认。
export function stageIndex(stage) {
  if (!stage) return -1;
  return TIMELINE_STAGES.findIndex(
    (item) => item.key === stage || item.label === stage,
  );
}

// group: { no, title } 表示一级节点标题；没有 group 的节点直接挂在当前一级下。
// kinds: 该节点关联的发展程序记录类型（后端 member_procedures.kind）。
// materials: 卷内目录编号（与 archive-checklist.js 的 code 一致）。
// stage: 节点所属阶段键，用于判断"是否已进入该阶段"。
export const TIMELINE_NODES = [
  {
    no: "1",
    group: { no: "1", title: "递交入党申请书" },
    stage: "applicant",
    title: "递交入党申请书与党组织谈话",
    detail: "收到申请书后 1 个月内派人谈话；申请书须本人书写签名。",
    kinds: [],
    materials: ["m01", "m02"],
    // 申请人是档案起点：进入档案即视为申请人身份成立，节点按已发生过处理。
    baseline: true,
  },
  {
    no: "2",
    group: { no: "2", title: "入党积极分子的确定和培养教育" },
    stage: "activist",
    groupOnly: true,
    materials: [],
    kinds: [],
    title: "入党积极分子的确定和培养教育",
  },
  {
    no: "2.1",
    stage: "activist",
    title: "确定入党积极分子",
    detail: "推优或党员推荐、支委会讨论、公示、基层党委备案。",
    kinds: [],
    materials: ["m03", "m04", "m05", "m06", "m07"],
  },
  {
    no: "2.2",
    stage: "activist",
    title: "培养教育考察",
    detail: "指定 1–2 名培养联系人，按季度考察、半年评价，参加党校培训。",
    kinds: ["contacts"],
    materials: ["m08", "m09", "m10"],
  },
  {
    no: "2.3",
    stage: "activist",
    title: "二级党组织审议与组织员签字",
    detail: "院系党组织审议、专职组织员签字，按学校节点单独登记。",
    kinds: ["secondary_review"],
    materials: [],
  },
  {
    no: "3",
    group: { no: "3", title: "发展对象的确定和考察" },
    stage: "candidate",
    groupOnly: true,
    materials: [],
    kinds: [],
    title: "发展对象的确定和考察",
  },
  {
    no: "3.1",
    stage: "candidate",
    title: "确定发展对象",
    detail: "积极分子培养满 1 年，听取党内外意见、支委会讨论、公示 5 个工作日、备案。",
    kinds: ["publicity"],
    materials: ["m11", "m12", "m13", "m14", "m15", "m16"],
  },
  {
    no: "3.2",
    stage: "candidate",
    title: "政治审查与短期集中培训",
    detail: "未经政治审查不能发展入党；培训结业证书按发展对象培训班登记。",
    kinds: [],
    materials: ["m17", "m18", "m19", "m20"],
  },
  {
    no: "3.3",
    stage: "candidate",
    title: "支委会审查、上级预审与入党志愿书",
    detail: "预审合格后发放《入党志愿书》，填写后交支部审核。",
    kinds: ["branch_committee_review", "upper_pre_review", "application_form"],
    materials: ["m21", "m22", "m24"],
  },
  {
    no: "4",
    group: { no: "4", title: "预备党员的接收" },
    stage: "probationary",
    groupOnly: true,
    materials: [],
    kinds: [],
    title: "预备党员的接收",
  },
  {
    no: "4.1",
    stage: "probationary",
    title: "支部大会讨论接收",
    detail: "赞成票须超过应到会有表决权正式党员的半数。",
    kinds: ["branch_vote"],
    // 同一 kind 下有接收票决和转正票决两条，本节点只取接收那次。
    pick: { branch_vote: (row) => (row.details || {}).meeting_for === "reception" },
    materials: ["m23", "m25"],
  },
  {
    no: "4.2",
    stage: "probationary",
    title: "上级党委谈话审批、备案与宣誓",
    detail: "上级党委派人谈话、审批并报再上一级备案，编入党支部和党小组后组织宣誓。",
    kinds: ["upper_talk", "higher_record", "party_group"],
    materials: ["m26", "m27", "m28"],
  },
  {
    no: "5",
    group: { no: "5", title: "预备党员教育考察与转正" },
    stage: "member",
    groupOnly: true,
    materials: [],
    kinds: [],
    title: "预备党员教育考察与转正",
  },
  {
    no: "5.1",
    stage: "probationary",
    title: "预备期教育考察与转正申请",
    detail: "预备期一年，每半年至少一次思想汇报；期满前 1–2 周提出转正申请。",
    kinds: [],
    materials: ["m29", "m30", "m31", "m32"],
  },
  {
    no: "5.2",
    stage: "probationary",
    title: "支部大会讨论转正",
    detail: "听取党内外意见、支委会审查、公示后提交支部大会讨论。",
    kinds: ["branch_vote"],
    // 转正票决：只取 meeting_for=conversion 那一条，不把接收票决算进来。
    pick: { branch_vote: (row) => (row.details || {}).meeting_for === "conversion" },
    materials: ["m33", "m34", "m35", "m36", "m37"],
  },
  {
    no: "5.3",
    stage: "member",
    title: "上级党委审批与材料归档",
    detail: "转正结果登记后归档，档案材料按卷内目录 38 项保存。",
    kinds: ["probation_outcome"],
    materials: ["m38"],
  },
];

const NODE_STATUS = {
  done: { label: "已完成", tone: "done" },
  current: { label: "进行中", tone: "current" },
  missing: { label: "待登记", tone: "missing" },
  pending: { label: "未开始", tone: "pending" },
};

export function nodeStatusMeta(status) {
  return NODE_STATUS[status] || NODE_STATUS.pending;
}

function toRank(stage) {
  return stageIndex(stage);
}

// 程序记录的终态集合：与后端 PROCEDURE_DONE_STATUS 同口径。
const PROCEDURE_DONE_STATUS = new Set([
  "assigned",
  "confirmed",
  "passed",
  "completed",
  "qualified",
  "recorded",
  "reviewed",
]);

function kindItems(procedures, kind) {
  const items = procedures?.[kind]?.items;
  return Array.isArray(items) ? items : [];
}

// 同一 kind 可能有多条记录（如接收票决与转正票决），节点可用 pick 指定取哪一条。
function pickedItems(procedures, node, kind) {
  const rows = kindItems(procedures, kind);
  const filter = node.pick?.[kind];
  return filter ? rows.filter((row) => filter(row)) : rows;
}

function kindSatisfied(procedures, node, kind) {
  if (!node.pick?.[kind]) return Boolean(procedures?.[kind]?.satisfied);
  return pickedItems(procedures, node, kind).some((row) =>
    PROCEDURE_DONE_STATUS.has(row.status),
  );
}

function kindDate(procedures, node, kind) {
  if (!node.pick?.[kind]) {
    return procedures?.[kind]?.current?.occurred_on || "";
  }
  const dates = pickedItems(procedures, node, kind)
    .filter((row) => PROCEDURE_DONE_STATUS.has(row.status))
    .map((row) => row.occurred_on)
    .filter(Boolean)
    .sort();
  return dates.length ? dates[dates.length - 1] : "";
}

/**
 * 计算节点状态。
 *
 * 规则（可在后续按学校口径调整）：
 * - 关联了程序记录的节点：全部程序 satisfied 记为已完成，否则按当前位置判定进行中/待登记。
 * - 未关联程序记录的节点：按阶段位置判定，阶段已越过记为"阶段已完成"（byStage），
 *   但仍然标明"明细未单独登记"，不冒充审批结论。
 * - baseline 节点（递交申请书）在档案存在时即视为已完成。
 * - 当前节点只取第一个未完成节点，不用材料齐全度反推审批结论。
 */
export function buildTimeline({ stage, procedures, checklist }) {
  const currentRank = toRank(stage);
  const items = TIMELINE_NODES.map((node) => {
    const rank = toRank(node.stage);
    const satisfied = node.kinds.length
      ? node.kinds.every((kind) => kindSatisfied(procedures, node, kind))
      : null;
    let done = false;
    let byStage = false;
    if (node.groupOnly) {
      done = null;
    } else if (node.baseline) {
      done = true;
    } else if (satisfied === true) {
      // 已登记的程序事实优先：即使阶段登记落后，节点也按记录记为已完成。
      done = true;
    } else if (rank < 0) {
      done = false;
    } else if (rank < currentRank) {
      // 阶段已经走过但没有程序记录：标为"按阶段完成"，不冒充审批结论。
      done = true;
      byStage = true;
    } else {
      done = false;
    }
    const dates = node.kinds
      .map((kind) => kindDate(procedures, node, kind))
      .filter(Boolean)
      .sort();
    return {
      ...node,
      rank,
      done,
      byStage,
      date: dates.length ? dates[dates.length - 1] : "",
      materials: materialsOf(node, checklist),
    };
  });

  let currentIndex = items.findIndex((item) => !item.groupOnly && item.done === false);
  if (currentIndex < 0) currentIndex = -1;

  return items.map((item, index) => {
    if (item.groupOnly) {
      return { ...item, status: "group", isCurrent: false };
    }
    const laterDone = items
      .slice(index + 1)
      .some((next) => !next.groupOnly && next.done === true);
    const isCurrent = index === currentIndex;
    if (item.done) return { ...item, status: "done", isCurrent: false };
    // 未完成但后续节点已有完成记录 = 这一步漏登记，标"待登记"而不是"未开始"。
    if (isCurrent) {
      return { ...item, status: laterDone ? "missing" : "current", isCurrent: true };
    }
    if (laterDone || (item.rank >= 0 && item.rank < currentRank)) {
      return { ...item, status: "missing", isCurrent: false };
    }
    return { ...item, status: "pending", isCurrent: false };
  });
}

export function materialsOf(node, checklist) {
  if (!node.materials?.length || !checklist?.sections) return [];
  const index = new Map();
  for (const section of checklist.sections) {
    for (const item of section.items || []) {
      index.set(item.code, item);
    }
  }
  return node.materials
    .map((code) => index.get(code))
    .filter(Boolean)
    .map((item) => ({
      code: item.code,
      no: item.no,
      name: item.name,
      status: item.status,
      statusLabel: item.status_label || item.status,
      note: item.note || "",
      materialId: item.material_id || "",
    }));
}

export function summarizeNodeMaterials(node) {
  const total = node.materials.length;
  if (!total) return "";
  const archived = node.materials.filter((item) =>
    ["ok", "archived"].includes(item.status),
  ).length;
  return `${archived}/${total} 已归档`;
}

// 组织树维护接口：读、建、改（不含删除；停用以 is_active=false 表达，保留历史与归属）。
// 平台管理员与学校管理员共用同一组接口：
// - 学校管理员省略 tenant_id，按登录租户生效；
// - 平台管理员显式传 tenant_id，用于开通学校后先建组织根。
// 权限口径见后端 identity_service.IDENTITY_MANAGE（仅 system_admin / school_admin）。
import { request } from "./api.js";

const key = encodeURIComponent;
const json = (method, body) => ({ method, body: JSON.stringify(body) });
const query = (params = {}) => {
  const clean = Object.fromEntries(
    Object.entries(params).filter(([, value]) => value !== "" && value != null),
  );
  const suffix = new URLSearchParams(clean).toString();
  return suffix ? `?${suffix}` : "";
};

export const orgAdminApi = {
  list: (tenantId) =>
    request("/admin/organizations" + query({ tenant_id: tenantId })),
  create: (tenantId, body) =>
    request(
      "/admin/organizations" + query({ tenant_id: tenantId }),
      json("POST", body),
    ),
  update: (tenantId, id, body) =>
    request(
      `/admin/organizations/${key(id)}` + query({ tenant_id: tenantId }),
      json("PATCH", body),
    ),
};

// 组织类型与父子约束：与后端 identity_service.ORG_PARENTS 保持同一口径，
// 前端先用它收敛下拉选项，避免用户选出必然被 422 拒绝的组合。
export const ORG_TYPE_LABELS = {
  school: "学校党委",
  department: "二级党组织",
  branch: "党支部",
};
export const ORG_ALLOWED_CHILDREN = {
  school: ["department", "branch"],
  department: ["branch"],
  branch: [],
};
export const ORG_ALLOWED_PARENTS = {
  school: [],
  department: ["school"],
  branch: ["school", "department"],
};

export function orgRows(payload) {
  if (Array.isArray(payload)) return payload;
  return payload?.items || [];
}

export function orgForest(rows) {
  const nodes = new Map(
    rows.map((row) => [row.id, { ...row, children: [] }]),
  );
  const roots = [];
  for (const node of nodes.values()) {
    const parent = nodes.get(node.parent_id);
    if (parent && parent.id !== node.id) parent.children.push(node);
    else roots.push(node);
  }
  const byName = (a, b) => a.name.localeCompare(b.name, "zh-CN");
  const sort = (list) => {
    list.sort(byName);
    list.forEach((node) => sort(node.children));
    return list;
  };
  return sort(roots);
}

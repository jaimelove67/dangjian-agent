import { useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  Buildings,
  CheckCircle,
  PencilSimple,
  Plus,
  TreeStructure,
} from "@phosphor-icons/react";
import {
  ORG_ALLOWED_CHILDREN,
  ORG_TYPE_LABELS,
  orgAdminApi,
  orgForest,
  orgRows,
} from "../org-admin-api.js";
import { Badge, ErrorBox, Field, Loading } from "../components";

/**
 * 组织树维护：读、建、改（停用），平台端与学校端共用。
 *
 * 表单以「当前视图切换」呈现而不是再弹一层对话框，因为平台端本来就在弹窗里用，
 * 嵌套 dialog 在部分浏览器与移动端会抢焦点。所有父子类型约束在提交前先收敛，
 * 后端仍会二次校验（ORG_PARENTS / 唯一学校根 / 无环）。
 */
export function OrgTreeEditor({ tenantId, onChanged }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState(null);
  const [flash, setFlash] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    orgAdminApi
      .list(tenantId)
      .then((payload) => active && setRows(orgRows(payload)))
      .catch((failure) => active && setError(failure))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [tenantId, tick]);

  const list = rows || [];
  const forest = useMemo(() => orgForest(list), [list]);
  const root = list.find((row) => row.org_type === "school");
  const counts = {
    school: list.filter((row) => row.org_type === "school").length,
    department: list.filter((row) => row.org_type === "department").length,
    branch: list.filter((row) => row.org_type === "branch").length,
  };

  function reload(message) {
    setFlash(message || "");
    setTick((value) => value + 1);
    onChanged?.();
  }

  function openCreate(parent = null) {
    setFormError(null);
    setFlash("");
    if (!parent) {
      if (!root) {
        setDraft({ mode: "create", type: "school", parentId: "" });
        return;
      }
      const allowed = ORG_ALLOWED_CHILDREN[root.org_type] || [];
      setDraft({
        mode: "create",
        type: allowed[0] || "department",
        parentId: root.id,
      });
      return;
    }
    const allowed = ORG_ALLOWED_CHILDREN[parent.org_type] || [];
    if (!allowed.length) return;
    setDraft({ mode: "create", type: allowed[0], parentId: parent.id });
  }

  function openEdit(org) {
    setFormError(null);
    setFlash("");
    setDraft({
      mode: "edit",
      org,
      type: org.org_type,
      parentId: org.parent_id || "",
    });
  }

  function changeParent(parentId) {
    setDraft((current) => {
      const parent = list.find((row) => row.id === parentId);
      const allowed = parent
        ? ORG_ALLOWED_CHILDREN[parent.org_type] || []
        : ["school"];
      return {
        ...current,
        parentId,
        type: allowed.includes(current.type) ? current.type : allowed[0],
      };
    });
  }

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setFormError(null);
    try {
      const form = new FormData(event.currentTarget);
      const name = String(form.get("name") || "").trim();
      if (!name) throw new Error("请填写组织名称。");
      if (name.length > 100) throw new Error("组织名称不能超过 100 个字。");
      const leader = {};
      for (const key of ["leader_name", "leader_title", "leader_phone"]) {
        const raw = String(form.get(key) || "").trim();
        if (key === "leader_name" && raw.length > 50)
          throw new Error("负责人姓名不能超过 50 个字。");
        if (key === "leader_title" && raw.length > 50)
          throw new Error("负责人职务不能超过 50 个字。");
        if (key === "leader_phone" && raw.length > 20)
          throw new Error("联系电话不能超过 20 个字。");
        leader[key] = raw || null;
      }
      if (draft.mode === "create") {
        if (draft.type !== "school" && !draft.parentId)
          throw new Error("请选择上级组织。");
        if (draft.type === "school" && root)
          throw new Error("本校已有学校根组织，不能再建一个。");
        await orgAdminApi.create(tenantId, {
          name,
          org_type: draft.type,
          parent_id: draft.type === "school" ? null : draft.parentId,
          ...leader,
        });
        setDraft(null);
        reload(`已建立「${name}」，可继续添加下级组织。`);
      } else {
        const isActive = form.get("is_active") !== "false";
        await orgAdminApi.update(tenantId, draft.org.id, {
          name,
          ...(draft.type === "school" ? {} : { parent_id: draft.parentId || null }),
          ...leader,
          is_active: isActive,
        });
        setDraft(null);
        reload(`已保存「${name}」。`);
      }
    } catch (failure) {
      setFormError(failure);
    } finally {
      setBusy(false);
    }
  }

  if (draft) {
    const typeOptions = draft.parentId
      ? ORG_ALLOWED_CHILDREN[
          list.find((row) => row.id === draft.parentId)?.org_type
        ] || []
      : ["school"];
    const editing = draft.mode === "edit";
    return (
      <div className="org-editor">
        <div className="org-editor-heading">
          <button
            className="text-button muted"
            onClick={() => {
              setDraft(null);
              setFormError(null);
            }}
            disabled={busy}
          >
            <ArrowLeft size={15} />
            返回组织树
          </button>
          <strong>
            {editing ? `编辑：${draft.org.name}` : "新增组织"}
          </strong>
        </div>
        <form onSubmit={submit}>
          <div className="form-grid">
            {editing ? (
              <Field label="组织类型" full>
                <input value={ORG_TYPE_LABELS[draft.type]} readOnly />
              </Field>
            ) : (
              <Field label="上级组织" required full>
                <select
                  value={draft.parentId}
                  onChange={(event) => changeParent(event.target.value)}
                >
                  <option value="" disabled={!!root}>
                    — 作为学校根组织 —
                  </option>
                  {list.map((row) => (
                    <option
                      key={row.id}
                      value={row.id}
                      disabled={
                        row.is_active === false ||
                        !(ORG_ALLOWED_CHILDREN[row.org_type] || []).length
                      }
                    >
                      {row.name}（{ORG_TYPE_LABELS[row.org_type]}）
                    </option>
                  ))}
                </select>
              </Field>
            )}
            {!editing && (
              <Field label="组织类型" required full>
                <select
                  value={draft.type}
                  onChange={(event) =>
                    setDraft((current) => ({
                      ...current,
                      type: event.target.value,
                    }))
                  }
                >
                  {typeOptions.map((type) => (
                    <option key={type} value={type}>
                      {ORG_TYPE_LABELS[type]}
                    </option>
                  ))}
                </select>
              </Field>
            )}
            <Field label="组织名称" required full>
              <input
                name="name"
                required
                maxLength={100}
                defaultValue={editing ? draft.org.name : ""}
                placeholder="按上级批复的规范名称填写，例如：计算机学院党委"
              />
            </Field>
            <Field label="负责人姓名">
              <input
                name="leader_name"
                maxLength={50}
                defaultValue={editing ? draft.org.leader_name || "" : ""}
              />
            </Field>
            <Field label="负责人职务">
              <input
                name="leader_title"
                maxLength={50}
                defaultValue={editing ? draft.org.leader_title || "" : ""}
                placeholder="例如：党委书记、党支部书记"
              />
            </Field>
            <Field label="联系电话">
              <input
                name="leader_phone"
                maxLength={20}
                defaultValue={editing ? draft.org.leader_phone || "" : ""}
                placeholder="选填，便于工作联络"
              />
            </Field>
            {editing && (
              <Field label="组织状态">
                <select
                  name="is_active"
                  defaultValue={draft.org.is_active === false ? "false" : "true"}
                >
                  <option value="true">启用</option>
                  <option value="false">停用</option>
                </select>
              </Field>
            )}
            <p className="inline-note field full">
              {editing
                ? "停用后该组织不再出现在选人、选组织的下拉框里，已有档案与材料保留；停用前需先停用其下级组织。"
                : "二级党组织须挂在学校党委下，党支部可挂学校或二级党组织；组织和人员信息以学校党委批复为准。"}
            </p>
          </div>
          {formError && <ErrorBox error={formError} />}
          <div className="modal-actions">
            <button
              type="button"
              className="button secondary"
              onClick={() => {
                setDraft(null);
                setFormError(null);
              }}
              disabled={busy}
            >
              取消
            </button>
            <button type="submit" className="button primary" disabled={busy}>
              {busy ? "正在保存…" : editing ? "保存修改" : "建立组织"}
            </button>
          </div>
        </form>
      </div>
    );
  }

  return (
    <div className="org-editor">
      <div className="org-editor-toolbar">
        <span className="muted">
          {error
            ? "—"
            : loading
              ? "正在加载组织…"
              : `${counts.school} 个学校党委 · ${counts.department} 个二级党组织 · ${counts.branch} 个党支部`}
        </span>
        <button
          className="button primary"
          onClick={() => openCreate(null)}
          disabled={!!error || loading}
        >
          <Plus size={17} />
          {root ? "新增组织" : "新增学校根组织"}
        </button>
      </div>
      {flash && (
        <p className="inline-note org-editor-flash">
          <CheckCircle size={16} weight="fill" />
          {flash}
        </p>
      )}
      {error ? (
        <ErrorBox error={error} retry={() => setTick((value) => value + 1)} />
      ) : loading && !list.length ? (
        <Loading />
      ) : !forest.length ? (
        <div className="org-editor-empty">
          <TreeStructure size={40} weight="duotone" />
          <h3>这所学校还没有组织树</h3>
          <p>
            先建立学校党委（根组织），再逐级添加二级党组织与党支部。组织建立后，才能创建与之匹配的管理账号。
          </p>
          <button className="button primary" onClick={() => openCreate(null)}>
            <Plus size={17} />
            建立学校根组织
          </button>
        </div>
      ) : (
        <ul className="org-admin-tree">
          <OrgRows
            nodes={forest}
            depth={0}
            onCreate={openCreate}
            onEdit={openEdit}
          />
        </ul>
      )}
      <p className="page-note">
        组织只增不删：撤销党组织请把状态改为停用，历史档案、材料与审计记录随之保留。组织调整后，账号所属组织需在账号管理中一并核对。
      </p>
    </div>
  );
}

function OrgRows({ nodes, depth, onCreate, onEdit }) {
  return (
    <>
      {nodes.map((node) => {
        const canHaveChildren = (ORG_ALLOWED_CHILDREN[node.org_type] || []).length;
        return (
          <li key={node.id} className="org-admin-item">
            <div
              className={`org-admin-row${node.is_active === false ? " is-inactive" : ""}`}
              style={{ paddingLeft: 12 + depth * 20 }}
            >
              <span className="org-admin-name">
                {node.org_type === "branch" ? (
                  <TreeStructure size={17} />
                ) : (
                  <Buildings size={17} />
                )}
                {node.name}
                <Badge>{ORG_TYPE_LABELS[node.org_type]}</Badge>
                {node.is_active === false && <Badge tone="orange">已停用</Badge>}
              </span>
              <span className="org-admin-meta">
                {node.leader_name
                  ? `${node.leader_name}${node.leader_title ? ` · ${node.leader_title}` : ""}`
                  : "未登记负责人"}
              </span>
              <span className="org-admin-actions">
                {canHaveChildren > 0 && node.is_active !== false && (
                  <button
                    className="text-button link"
                    onClick={() => onCreate(node)}
                  >
                    <Plus size={14} />
                    新增下级
                  </button>
                )}
                <button
                  className="text-button link"
                  onClick={() => onEdit(node)}
                >
                  <PencilSimple size={14} />
                  编辑
                </button>
              </span>
            </div>
            {node.children.length > 0 && (
              <ul className="org-admin-subtree">
                <OrgRows
                  nodes={node.children}
                  depth={depth + 1}
                  onCreate={onCreate}
                  onEdit={onEdit}
                />
              </ul>
            )}
          </li>
        );
      })}
    </>
  );
}

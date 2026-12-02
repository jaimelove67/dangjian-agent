import { useState } from "react";
import { CaretRight } from "@phosphor-icons/react";
import { useApp } from "../app-context";

const STATUS_LABELS = {
  pending: "待确认",
  executed: "已生成草稿",
  failed: "办理失败",
  rejected: "已取消",
  expired: "已过期",
};

const FIELD_META = {
  activity_type: {
    type: "select",
    options: [
      ["branch_member_meeting", "支部大会"],
      ["branch_committee_meeting", "支委会"],
      ["party_group_meeting", "党小组会"],
      ["party_lecture", "党课"],
      ["organizational_life_meeting", "组织生活会"],
      ["other", "其他组织生活"],
    ],
  },
  category: {
    type: "select",
    options: [
      ["notice", "通知公告"],
      ["publicity", "公示事项"],
    ],
  },
  scheduled_on: { type: "date" },
  starts_on: { type: "date" },
  expires_on: { type: "date" },
  meeting_time: { type: "time" },
  agenda: { type: "textarea" },
  notice: { type: "textarea" },
  content: { type: "textarea" },
};

/**
 * 待确认操作卡片：确认前可修改白名单字段，确认后才执行写操作。
 */
export function QaActionCard({ action, onConfirm, onCancel }) {
  const { navigate } = useApp();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const status = action.status || "pending";
  const result = action.result || null;
  const editable = new Set(action.editable || []);
  const initial = Object.fromEntries(
    (action.fields || []).map((field) => [
      field.key,
      field.raw ?? field.value ?? "",
    ]),
  );
  const [values, setValues] = useState(initial);
  const dirty = Object.keys(initial).filter(
    (key) => editable.has(key) && (values[key] ?? "") !== (initial[key] ?? ""),
  );

  function change(key, value) {
    setValues((previous) => ({ ...previous, [key]: value }));
  }

  async function run(kind) {
    setBusy(kind);
    setError("");
    try {
      if (kind === "confirm") {
        const changes = {};
        for (const key of editable) {
          const value = values[key] ?? "";
          if (value === (initial[key] ?? "")) continue;
          const meta = FIELD_META[key] || {};
          changes[key] = meta.type === "date" && value === "" ? null : value;
        }
        await onConfirm(action, changes);
      } else {
        await onCancel(action);
      }
    } catch (failure) {
      setError(failure.message || "操作未完成，请稍后重试。");
    } finally {
      setBusy("");
    }
  }

  return (
    <div className={`qa-action ${status}`}>
      <div className="qa-action-head">
        <strong>{action.title}</strong>
        <span>
          {STATUS_LABELS[status] || status}
          {status === "pending" && dirty.length > 0 ? ` · 已修改 ${dirty.length} 项` : ""}
        </span>
      </div>
      {action.fields?.length > 0 && (
        <div className="qa-action-fields">
          {action.fields.map((field) => {
            const meta = FIELD_META[field.key] || { type: "text" };
            const canEdit = status === "pending" && editable.has(field.key);
            if (!canEdit) {
              return (
                <div className="qa-action-row" key={field.key}>
                  <span>{field.label}</span>
                  <div>{field.value || "未填写"}</div>
                </div>
              );
            }
            const value = values[field.key] ?? "";
            return (
              <label className="qa-action-row" key={field.key}>
                <span>{field.label}</span>
                {meta.type === "textarea" ? (
                  <textarea
                    rows={3}
                    value={value}
                    disabled={Boolean(busy)}
                    onChange={(event) => change(field.key, event.target.value)}
                  />
                ) : meta.type === "select" ? (
                  <select
                    value={value}
                    disabled={Boolean(busy)}
                    onChange={(event) => change(field.key, event.target.value)}
                  >
                    {meta.options.map(([option, label]) => (
                      <option key={option} value={option}>
                        {label}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type={meta.type}
                    value={value}
                    disabled={Boolean(busy)}
                    onChange={(event) => change(field.key, event.target.value)}
                  />
                )}
              </label>
            );
          })}
        </div>
      )}
      {error && <p className="qa-action-error">{error}</p>}
      {status === "pending" && (
        <p className="qa-action-note">
          请核对并修改需调整的字段；确认后才会写入草稿，10 分钟内有效。
        </p>
      )}
      {status === "pending" && (
        <div className="qa-action-actions">
          <button
            className="button primary"
            disabled={Boolean(busy)}
            onClick={() => run("confirm")}
          >
            {busy === "confirm" ? "正在生成…" : "确认生成草稿"}
          </button>
          <button
            className="button secondary"
            disabled={Boolean(busy)}
            onClick={() => run("cancel")}
          >
            {busy === "cancel" ? "正在取消…" : "取消"}
          </button>
        </div>
      )}
      {status === "executed" && result?.meeting_id && (
        <button className="text-button link" onClick={() => navigate("meetings")}>
          前往三会一课查看草稿 <CaretRight size={12} />
        </button>
      )}
      {status === "executed" && result?.notice_id && (
        <button className="text-button link" onClick={() => navigate("school-notices")}>
          前往通知公告查看草稿 <CaretRight size={12} />
        </button>
      )}
      {status === "executed" && result?.offering_id && (
        <button className="text-button link" onClick={() => navigate("learning")}>
          前往我的学习查看记录 <CaretRight size={12} />
        </button>
      )}
    </div>
  );
}

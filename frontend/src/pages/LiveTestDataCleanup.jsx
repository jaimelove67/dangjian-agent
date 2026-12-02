import { useState } from "react";
import { request } from "../api";
import { useStore } from "../store";

const RECORD_TYPES = [
  { value: "meeting", label: "会议记录" },
  { value: "personal_material", label: "个人材料" },
  { value: "development_material", label: "发展材料" },
];

const STATUS_LABELS = {
  draft: "草稿",
  recorded: "已登记",
  submitted: "已提交",
  approved: "已通过",
  returned: "已退回",
  archived: "已归档",
  pending: "待处理",
};

function formatTime(value) {
  return value
    ? new Date(value).toLocaleString("zh-CN", { hour12: false })
    : "—";
}

export function LiveTestDataCleanup() {
  const { notify } = useStore();
  const [recordType, setRecordType] = useState("meeting");
  const [recordId, setRecordId] = useState("");
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [cleaned, setCleaned] = useState(null);

  async function submit(confirm) {
    setError(null);
    setCleaned(null);
    if (!recordId.trim()) {
      setError(new Error("请填写记录编号。"));
      return;
    }
    if (reason.trim().length < 4) {
      setError(new Error("请填写至少 4 个字的清理原因。"));
      return;
    }
    setBusy(true);
    try {
      const data = await request("/admin/test-data-cleanup", {
        method: "POST",
        body: JSON.stringify({
          record_type: recordType,
          record_id: recordId.trim(),
          reason: reason.trim(),
          confirm,
        }),
      });
      if (confirm) {
        setPreview(null);
        setCleaned(data.record);
        notify(data.message || "记录已清理。");
      } else {
        setPreview(data.record);
        notify("预演完成，尚未写入数据库。");
      }
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="pops-tab-content">
      <section className="pops-section-heading">
        <div>
          <h2>测试数据清理</h2>
          <p>
            仅用于体验测试或联调留下的记录。按编号逐条软删除，不物理删除，不删除修订、审计、查阅回执和原件；操作保留审计记录。
          </p>
        </div>
      </section>
      <div className="cleanup-form">
        <label>
          <span>记录类型</span>
          <select
            value={recordType}
            onChange={(event) => {
              setRecordType(event.target.value);
              setPreview(null);
              setCleaned(null);
            }}
          >
            {RECORD_TYPES.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>记录编号</span>
          <input
            value={recordId}
            onChange={(event) => {
              setRecordId(event.target.value);
              setPreview(null);
              setCleaned(null);
            }}
            placeholder="从详情或接口响应中复制记录编号"
            maxLength={36}
          />
        </label>
        <label>
          <span>清理原因</span>
          <input
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="例如：清理 2026-11 体验测试数据"
            maxLength={200}
          />
        </label>
        <div className="inline-controls">
          <button
            className="button secondary"
            type="button"
            disabled={busy}
            onClick={() => submit(false)}
          >
            预演核对
          </button>
          <button
            className="button primary"
            type="button"
            disabled={busy || !preview || preview.id !== recordId.trim()}
            onClick={() => submit(true)}
          >
            确认软删除
          </button>
        </div>
      </div>
      <p className="inline-note">
        预演只显示记录摘要，不写库；确认后记录从业务列表隐藏，仍可由维护人员通过审计核对。平台管理员账号、普通业务账号不在此清理。
      </p>
      {error && (
        <p className="inline-note" role="alert">
          {error.message || "清理失败，请稍后重试。"}
        </p>
      )}
      {preview && (
        <section className="panel">
          <h3>待清理记录</h3>
          <dl className="detail-list">
            <dt>类型</dt>
            <dd>{preview.record_type_label}</dd>
            <dt>标题</dt>
            <dd>{preview.title}</dd>
            <dt>状态</dt>
            <dd>{STATUS_LABELS[preview.review_status] || preview.review_status}</dd>
            <dt>所属租户</dt>
            <dd>{preview.tenant_id}</dd>
            <dt>创建时间</dt>
            <dd>{formatTime(preview.created_at)}</dd>
            <dt>记录编号</dt>
            <dd>{preview.id}</dd>
          </dl>
        </section>
      )}
      {cleaned && (
        <section className="panel">
          <h3>清理结果</h3>
          <p>
            已软删除{cleaned.record_type_label}“{cleaned.title}”，审计记录已写入。
          </p>
        </section>
      )}
    </div>
  );
}

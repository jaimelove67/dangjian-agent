import { useEffect, useState } from "react";
import { ArrowsClockwise, Bell, PaperPlaneTilt, Trash } from "@phosphor-icons/react";
import { useApp } from "../app-context";
import { useStore } from "../store";
import { IS_LIVE, backend } from "../api";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, PageHeader, Tabs } from "../components";

const SENDER_ROLES = new Set([
  "school_admin",
  "department_admin",
  "branch_secretary",
  "organizer",
]);
const CATEGORIES = [
  ["reminder", "工作提醒"],
  ["study", "学习提醒"],
  ["meeting", "会议提醒"],
  ["material", "材料提醒"],
  ["other", "其他"],
];

export function Notifications() {
  const { session } = useApp();
  const { notify } = useStore();
  const canSend = SENDER_ROLES.has(session.user.role);
  const [tab, setTab] = useState("收件箱");
  const [inbox, setInbox] = useState({ items: [], total: 0, unread: 0 });
  const [sent, setSent] = useState({ items: [], total: 0 });
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [selected, setSelected] = useState(null);
  const [form, setForm] = useState(null);
  const [mode, setMode] = useState("org");
  const [recipientQuery, setRecipientQuery] = useState("");
  const [recipientId, setRecipientId] = useState("");
  const [recipients, setRecipients] = useState([]);
  const [busy, setBusy] = useState(false);
  const [orgs, setOrgs] = useState([]);

  const payload = tab === "收件箱" ? inbox : sent;

  function load(nextPage = page) {
    if (!IS_LIVE) return;
    setLoading(true);
    setError(null);
    const request =
      tab === "收件箱"
        ? backend.notificationsInbox(nextPage, 20)
        : backend.notificationsSent(nextPage, 20);
    request
      .then((value) => {
        if (tab === "收件箱")
          setInbox({
            items: value?.items || [],
            total: value?.total || 0,
            unread: value?.unread || 0,
          });
        else
          setSent({ items: value?.items || [], total: value?.total || 0 });
      })
      .catch(setError)
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    setPage(1);
    load(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  useEffect(() => {
    if (!IS_LIVE || !canSend) return;
    let active = true;
    backend
      .organizations()
      .then((value) => {
        if (active) setOrgs(Array.isArray(value) ? value : value?.items || []);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [canSend]);

  useEffect(() => {
    if (!form || mode !== "user") return;
    let active = true;
    const timer = setTimeout(() => {
      backend
        .notificationRecipients(recipientQuery)
        .then((value) => {
          if (active) setRecipients(value?.items || []);
        })
        .catch(() => {});
    }, 250);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [form, mode, recipientQuery]);

  function openForm() {
    setMode("org");
    setRecipientId("");
    setRecipientQuery("");
    setRecipients([]);
    setError(null);
    setForm(true);
  }

  async function open(item) {
    setSelected(item);
    if (item.read_at) return;
    try {
      const updated = await backend.notificationRead(item.id);
      setInbox((previous) => ({
        ...previous,
        unread: Math.max(0, previous.unread - 1),
        items: previous.items.map((row) =>
          row.id === item.id ? { ...row, read_at: updated.read_at } : row,
        ),
      }));
    } catch (failure) {
      setError(failure);
    }
  }

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = new FormData(event.currentTarget);
      if (mode === "user" && !recipientId) {
        setError(new Error("请选择接收人员。"));
        return;
      }
      await backend.notificationSend({
        title: String(body.get("title") || "").trim(),
        content: String(body.get("content") || "").trim(),
        category: body.get("category"),
        ...(mode === "user"
          ? { recipient_id: recipientId }
          : { org_unit_id: body.get("org_unit_id") || undefined }),
      });
      setForm(false);
      notify("站内提醒已发送");
      load(page);
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }

  async function withdraw(item) {
    setBusy(true);
    try {
      await backend.notificationWithdraw(item.id);
      setSent((previous) => ({
        ...previous,
        items: previous.items.map((row) =>
          row.id === item.id ? { ...row, status: "withdrawn" } : row,
        ),
      }));
      notify("站内提醒已撤回");
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }

  if (!IS_LIVE) {
    return (
      <section className="panel workspace-panel">
        <PageHeader title="站内提醒" subtitle="校内有权限的组织人员向党员发送的工作提醒" />
        <Empty
          title="站内提醒在真实业务环境使用"
          description="本地工作区不模拟站内收发记录；连接后端后可查看收件箱、标记已读并撤回本人发出的提醒。"
        />
      </section>
    );
  }

  return (
    <section className="panel workspace-panel">
      <PageHeader
        title="站内提醒"
        subtitle="按组织或本人接收的工作提醒；只记录站内收发和已读，不外发短信或邮件"
        action={
          <div className="inline-controls">
            <button className="button secondary" onClick={() => load(page)} disabled={loading}>
              <ArrowsClockwise size={15} /> 刷新
            </button>
            {canSend && (
              <button className="button primary" onClick={openForm}>
                <PaperPlaneTilt size={15} /> 发送提醒
              </button>
            )}
          </div>
        }
      />
      <Tabs items={canSend ? ["收件箱", "我发出的"] : ["收件箱"]} active={tab} onChange={setTab} />
      {tab === "收件箱" && (
        <p className="page-note">
          未读 {inbox.unread} 条 · 共 {inbox.total} 条
        </p>
      )}
      {error && <ErrorBox error={error} />}
      {loading ? (
        <Loading />
      ) : payload.items.length === 0 ? (
        <Empty
          title="暂无站内提醒"
          description={tab === "收件箱" ? "当前账号暂无组织或个人定向提醒。" : "还没有发出提醒。"}
        />
      ) : (
        <div className="notification-list">
          {payload.items.map((item) => (
            <div
              className={`notification-item ${item.read_at ? "read" : "unread"}`}
              key={item.id}
            >
              <button className="notification-main" onClick={() => open(item)}>
                <span className="notification-title">
                  <Bell size={15} />
                  {item.title}
                  {!item.read_at && tab === "收件箱" && <Badge tone="red">未读</Badge>}
                  {item.status === "withdrawn" && <Badge tone="gray">已撤回</Badge>}
                </span>
                <small>
                  {item.category_label} · {item.sender_name || "未知发送人"} ·{" "}
                  {String(item.created_at).replace("T", " ").slice(0, 16)}
                  {typeof item.read_count === "number" ? ` · 已读 ${item.read_count} 人` : ""}
                </small>
              </button>
              {tab === "我发出的" && item.status === "sent" && (
                <button
                  className="text-button link"
                  disabled={busy}
                  onClick={() => withdraw(item)}
                >
                  <Trash size={13} /> 撤回
                </button>
              )}
            </div>
          ))}
        </div>
      )}
      {payload.total > 20 && (
        <div className="inline-controls">
          <button className="button secondary" disabled={page <= 1} onClick={() => { setPage(page - 1); load(page - 1); }}>
            上一页
          </button>
          <span className="page-note">第 {page} 页</span>
          <button
            className="button secondary"
            disabled={page * 20 >= payload.total}
            onClick={() => { setPage(page + 1); load(page + 1); }}
          >
            下一页
          </button>
        </div>
      )}
      {selected && (
        <Modal title={selected.title} onClose={() => setSelected(null)}>
          <p className="body-copy">
            {selected.category_label} · {selected.sender_name} ·{" "}
            {String(selected.created_at).replace("T", " ").slice(0, 16)}
          </p>
          <p className="business-content">{selected.content}</p>
        </Modal>
      )}
      {form && (
        <Modal title="发送站内提醒" onClose={() => setForm(null)}>
          <form onSubmit={submit}>
            <Field label="发送方式" required>
              <select
                value={mode}
                onChange={(event) => {
                  setMode(event.target.value);
                  setRecipientId("");
                }}
              >
                <option value="org">按组织发送</option>
                <option value="user">指定人员</option>
              </select>
            </Field>
            {mode === "org" ? (
              <Field label="接收组织" required>
                <select name="org_unit_id" required defaultValue="">
                  <option value="" disabled>
                    请选择接收组织
                  </option>
                  {orgs.map((org) => (
                    <option key={org.id} value={org.id}>
                      {org.name}
                    </option>
                  ))}
                </select>
              </Field>
            ) : (
              <>
                <Field label="搜索人员">
                  <input
                    value={recipientQuery}
                    onChange={(event) => setRecipientQuery(event.target.value)}
                    placeholder="输入姓名或账号"
                    maxLength={50}
                  />
                </Field>
                <Field label="接收人员" required>
                  <select
                    value={recipientId}
                    onChange={(event) => setRecipientId(event.target.value)}
                    required
                  >
                    <option value="">请选择接收人员</option>
                    {recipients.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name} · {item.org_unit_name || "未归属组织"}
                      </option>
                    ))}
                  </select>
                </Field>
              </>
            )}
            <Field label="提醒类别" required>
              <select name="category" defaultValue="reminder">
                {CATEGORIES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="提醒标题" required>
              <input name="title" maxLength={200} required />
            </Field>
            <Field label="提醒内容" required>
              <textarea name="content" rows={4} maxLength={5000} required />
            </Field>
            {error && <ErrorBox error={error} />}
            <div className="inline-controls">
              <button className="button primary" disabled={busy}>
                {busy ? "正在发送…" : "确认发送"}
              </button>
              <button type="button" className="button secondary" onClick={() => setForm(null)}>
                取消
              </button>
            </div>
          </form>
        </Modal>
      )}
    </section>
  );
}

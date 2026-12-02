import { useEffect, useState } from "react";
import { useApp } from "../app-context";
import { useStore } from "../store";
import { IS_LIVE, backend } from "../api";
import { roleApi } from "../role-api";
import { scopedMeetings, hasPermission } from "../roles";
import { newAudit } from "../role-data";
import { reviewDemoMeeting } from "../role-actions";
import {
  PageHeader,
  Tabs,
  SearchInput,
  Badge,
  Empty,
  Loading,
  ErrorBox,
  Modal,
  Field,
} from "../components";

export function ReviewCenter() {
  const { session } = useApp();
  const { data, update, notify } = useStore();
  const [tab, setTab] = useState("待审核");
  const [query, setQuery] = useState("");
  const [records, setRecords] = useState([]);
  const [generic, setGeneric] = useState([]);
  const [detail, setDetail] = useState(null);
  const [decision, setDecision] = useState("approved");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!IS_LIVE) return;
    let active = true;
    setBusy(true);
    Promise.all([
      hasPermission(session, "meeting.query")
        ? backend.meetings()
        : { items: [] },
      roleApi.reviews(),
    ])
      .then(([meetings, reviews]) => {
        if (active) {
          setRecords(
            (meetings.items || [])
              .filter(
                (m) =>
                  m.submitted_by ||
                  ["pending", "approved", "rejected"].includes(m.review_status),
              )
              .map((m) => ({
                ...m,
                title: m.title,
                date: m.scheduled_on,
                status:
                  m.review_status === "pending"
                    ? "待审核"
                    : m.review_status === "approved"
                      ? "已完成"
                      : "已退回",
                orgId: m.org_unit_id,
                organization:
                  m.org_name ||
                  (m.organization && !/^[0-9a-f-]{36}$/i.test(m.organization)
                    ? m.organization
                    : "所属组织待核对"),
                minutes: m.transcript,
                review_kind: "meeting",
              })),
          );
          setGeneric(reviews.items || []);
        }
      })
      .catch((e) => {
        if (active) setError(e);
      })
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, [tick, session.user.id]);
  const meetings = IS_LIVE
    ? records
    : scopedMeetings(data, session).filter(
        (m) => m.submitted_by || m.status === "待审核",
      );
  const rows = meetings.filter(
    (m) =>
      m.title.includes(query) &&
      (tab === "待审核" ? m.status === "待审核" : m.status !== "待审核"),
  );
  async function open(m, kind = "meeting") {
    setError(null);
    setDecision("approved");
    if (kind === "generic") {
      setBusy(true);
      try {
        setDetail({
          ...(await roleApi.reviewDetail(m.id)),
          review_kind: "generic",
        });
      } catch (e) {
        setError(e);
      } finally {
        setBusy(false);
      }
    } else setDetail({ ...m, review_kind: "meeting" });
  }
  async function review(e) {
    e.preventDefault();
    const reason = new FormData(e.currentTarget).get("opinion").trim();
    setBusy(true);
    setError(null);
    try {
      if (!hasPermission(session, "admin.review"))
        throw new Error("当前账号没有审核权限。");
      if (detail.submitted_by === session.user.id)
        throw new Error("提交人不能审核自己的记录。");
      if (!reason) throw new Error("请填写审核意见。");
      if (IS_LIVE) {
        if (detail.review_kind === "generic") {
          await roleApi.decideReview(detail.id, {
            decision: decision === "approved" ? "approved" : "returned",
            source_version: detail.source_version,
            opinion: reason,
          });
        } else {
          await roleApi.meetingAction(
            detail.id,
            "review",
            detail.revision,
            reason,
            decision,
          );
        }
        setTick((t) => t + 1);
      } else {
        const current = data.meetings.find((m) => m.id === detail.id);
        const result = reviewDemoMeeting(
          session,
          current,
          detail.revision,
          decision,
          reason,
        );
        update("meetings", (prev) =>
          prev.map((m) => (m.id === result.id ? result : m)),
        );
        update("auditEntries", (prev) => [
          newAudit(
            session.user,
            decision === "approved" ? "审核通过会议纪要" : "退回会议纪要",
            "meeting",
            detail.id,
          ),
          ...prev,
        ]);
      }
      setDetail(null);
      notify(
        decision === "approved" ? "人工审核已登记" : "已退回，请提交人补充完善",
      );
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel workspace-panel">
      <PageHeader
        title="审核工作台"
        subtitle="逐项核对来源与版本，由授权人员独立作出决定"
      />
      <Tabs
        items={["待审核", "已处理", ...(IS_LIVE ? ["综合审核"] : [])]}
        active={tab}
        onChange={setTab}
      />
      <div className="table-toolbar">
        <SearchInput
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="搜索审核事项"
        />
        <span className="toolbar-spacer" />
        <span className="small-text muted">提交人和审核人分开办理</span>
      </div>
      {error && !detail && (
        <ErrorBox error={error} retry={() => setTick((t) => t + 1)} />
      )}
      <div className="table-scroll">
        <table>
          <thead>
            {tab === "综合审核" ? (
              <tr>
                <th>审核事项</th>
                <th>来源记录</th>
                <th>提交时间</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            ) : (
              <tr>
                <th>审核事项</th>
                <th>业务类型</th>
                <th>所属组织 / 来源</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            )}
          </thead>
          <tbody>
            {tab === "综合审核"
              ? generic
                  .filter((r) =>
                    `${r.source_kind} ${r.source_id}`.includes(query),
                  )
                  .map((r) => (
                    <tr key={r.id}>
                      <td>
                        {{
                          score: "辅助评分",
                          vote: "投票汇总",
                          member_review: "民主评议",
                          study_activity: "学习纪要",
                          study_plan: "学习计划",
                          assessment_report: "考核报告",
                          assessment_plan: "年度计划",
                          meeting: "组织生活",
                        }[r.source_kind] || "业务审核"}
                      </td>
                      <td>
                        <small className="cell-subtext">{r.source_id}</small>
                      </td>
                      <td>{r.created_at?.slice(0, 10)}</td>
                      <td>
                        <Badge tone={r.stale ? "red" : "orange"}>
                          {r.stale ? "来源已变更" : "待审核"}
                        </Badge>
                      </td>
                      <td>
                        <button
                          className="text-button link"
                          onClick={() => open(r, "generic")}
                        >
                          核对并审核
                        </button>
                      </td>
                    </tr>
                  ))
              : rows.map((m) => (
                  <tr key={m.id}>
                    <td>
                      {m.title}
                      <small className="cell-subtext">{m.date}</small>
                    </td>
                    <td>组织生活纪要</td>
                    <td>{m.organization}</td>
                    <td>
                      <Badge
                        tone={
                          m.status === "待审核"
                            ? "orange"
                            : m.status === "已完成"
                              ? "green"
                              : "red"
                        }
                      >
                        {m.status}
                      </Badge>
                    </td>
                    <td>
                      <button
                        className="text-button link"
                        onClick={() => open(m)}
                      >
                        {m.status === "待审核" ? "核对并审核" : "查看记录"}
                      </button>
                    </td>
                  </tr>
                ))}
          </tbody>
        </table>
        {busy && !detail && <Loading />}
        {!(tab === "综合审核" ? generic.length : rows.length) && !busy && (
          <Empty
            title="暂无此类审核事项"
            description="已提交的记录会按当前组织授权范围进入待办。"
          />
        )}
      </div>
      <div className="page-note">
        审核结果保留意见与版本。纪要审核通过后，电子归档仍须满足学校确认的归档政策。
      </div>
      {detail && (
        <Modal title="核对并审核" wide flat onClose={() => !busy && setDetail(null)}>
          <h3 className="review-title">{detail.title || "综合业务审核"}</h3>
          <div className="detail-meta">
            <Badge tone="orange">{detail.status}</Badge>
            <span>
              提交人：
              {detail.submitted_name ||
                data.accounts.find((a) => a.id === detail.submitted_by)?.name ||
                detail.submitted_by}
            </span>
            <span>
              当前版本：
              {detail.revision || detail.source_version?.slice(0, 10) || "—"}
            </span>
          </div>
          {detail.minutes ? (
            <div className="review-transcript">{detail.minutes}</div>
          ) : (
            <div className="inline-note">
              请先核对原始业务记录及其佐证：{detail.source_kind} /{" "}
              {detail.source_id}。
            </div>
          )}
          {detail.review_opinion && (
            <p className="body-copy">处理意见：{detail.review_opinion}</p>
          )}
          {detail.stale && (
            <ErrorBox
              error={
                new Error("来源记录已变更，请重新提交审核，当前版本不能通过。")
              }
            />
          )}{" "}
          {detail.submitted_by === session.user.id && (
            <div className="inline-note">
              这是由当前账号提交的记录，请切换另一位同范围授权组织人员审核。
            </div>
          )}
          {(detail.status === "待审核" || detail.review_kind === "generic") && (
            <form onSubmit={review}>
              <div className="review-decision">
                <label>
                  <input
                    type="radio"
                    name="decision"
                    checked={decision === "approved"}
                    onChange={() => setDecision("approved")}
                  />
                  审核通过
                </label>
                <label>
                  <input
                    type="radio"
                    name="decision"
                    checked={decision === "rejected"}
                    onChange={() => setDecision("rejected")}
                  />
                  退回补充
                </label>
              </div>
              <Field label="审核意见" required>
                <textarea
                  name="opinion"
                  required
                  rows={3}
                  maxLength={2000}
                  placeholder="请写明核对依据及处理意见"
                />
              </Field>
              {error && <ErrorBox error={error} />}
              <div className="modal-actions">
                <button
                  className="button secondary"
                  type="button"
                  disabled={busy}
                  onClick={() => setDetail(null)}
                >
                  取消
                </button>
                <button
                  className="button primary"
                  disabled={
                    busy ||
                    detail.submitted_by === session.user.id ||
                    detail.stale
                  }
                >
                  {busy ? "提交中…" : "提交审核决定"}
                </button>
              </div>
            </form>
          )}
        </Modal>
      )}
    </section>
  );
}

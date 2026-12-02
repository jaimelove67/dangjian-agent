/**
 * 参会台账：应到 / 实到 / 迟到 / 请假 / 缺席，按人下裁定，可导出存档。
 *
 * 只展示结论与操作入口，判定规则全部在后端：迟到、请假、缺席是"人的判断"，
 * 扫码只证明"何时到"，两者分表存放，这里只负责把结论呈现出来并允许改判。
 */

import { useCallback, useEffect, useState } from "react";
import { DownloadSimple, Info } from "@phosphor-icons/react";
import { downloadBlob } from "../components";
import { request } from "../api";

const KINDS = [
  { value: "", label: "按签到" },
  { value: "late", label: "迟到" },
  { value: "manual", label: "补签" },
  { value: "leave", label: "请假" },
  { value: "absent", label: "缺席" },
];

const TONE = {
  present: "ok",
  late: "warn",
  manual: "ok",
  leave: "info",
  absent: "muted",
};

function clockOf(value) {
  const time = String(value || "").split("T")[1] || "";
  return time.slice(0, 5);
}

export function SigninLedgerPanel({ meetingId, onHint }) {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const payload = await request(`/signin/m/${meetingId}/ledger`);
      setData(payload);
      setError("");
    } catch (err) {
      setError(err.message || "读取台账失败");
    }
  }, [meetingId]);

  useEffect(() => {
    load();
  }, [load]);

  async function changeMark(item, kind) {
    const key = `${item.participant_id}:${kind}`;
    setBusy(key);
    setError("");
    try {
      const payload = kind
        ? await request(`/signin/m/${meetingId}/marks`, {
            method: "POST",
            body: JSON.stringify({ participant_id: item.participant_id, kind, note: "" }),
          })
        : await request(`/signin/m/${meetingId}/marks/${item.participant_id}`, {
            method: "DELETE",
          });
      setData(payload);
      onHint?.(
        kind
          ? `已把「${item.name}」记为${KINDS.find((k) => k.value === kind)?.label}`
          : `已撤销「${item.name}」的裁定，回到扫码事实`,
      );
    } catch (err) {
      setError(err.message || "裁定失败");
    } finally {
      setBusy("");
    }
  }

  async function exportLedger() {
    setBusy("export");
    setError("");
    try {
      const blob = await request(`/signin/m/${meetingId}/ledger.csv`, { download: true });
      const day = data?.held_on || data?.scheduled_on || "";
      downloadBlob(blob, `${day}-${data?.title || "活动"}-签到台账.csv`);
      onHint?.("台账已导出");
    } catch (err) {
      setError(err.message || "导出失败");
    } finally {
      setBusy("");
    }
  }

  if (!data) {
    return (
      <div className="signin-ledger">
        {error ? <div className="signin-modal-error">{error}</div> : <p className="signin-ledger-empty">正在读取台账…</p>}
      </div>
    );
  }

  const summary = data.summary;
  const cells = [
    ["应到", summary.expected, ""],
    ["实到", summary.attended, "ok"],
    ["迟到", summary.late, "warn"],
    ["请假", summary.leave, "info"],
    ["缺席", summary.absent, "muted"],
    ["出勤率", summary.rate === null ? "—" : `${summary.rate}%`, ""],
  ];

  return (
    <div className="signin-ledger">
      <div className="signin-ledger-summary">
        {cells.map(([label, value, tone]) => (
          <div key={label} className={tone ? `tone-${tone}` : ""}>
            <span>{label}</span>
            <b>{value}</b>
          </div>
        ))}
        <button
          type="button"
          className="button secondary signin-ledger-export"
          onClick={exportLedger}
          disabled={busy === "export"}
        >
          <DownloadSimple size={15} /> {busy === "export" ? "导出中…" : "导出台账"}
        </button>
      </div>

      {data.unused && (
        <p className="signin-ledger-note">
          本场已生成签到码，但还没有任何签到记录：台账按名单显示为缺席，不代表真的没人到。
          如果已经开过会，请用「补签」逐人补录。
        </p>
      )}
      {error && <div className="signin-modal-error">{error}</div>}

      <div className="signin-ledger-table-wrap">
        <table className="signin-ledger-table">
          <thead>
            <tr>
              <th>序号</th>
              <th>姓名</th>
              <th>出勤</th>
              <th>签到时间</th>
              <th>裁定</th>
            </tr>
          </thead>
          <tbody>
            {data.members.map((item) => (
              <tr key={item.participant_id} className={item.conflict ? "conflict" : ""}>
                <td>{item.index}</td>
                <td>
                  {item.name}
                  {item.conflict && <span className="signin-ledger-flag">已扫码但被判缺席</span>}
                </td>
                <td>
                  <span className={`signin-ledger-badge tone-${TONE[item.status] || "muted"}`}>
                    {item.status_label}
                  </span>
                </td>
                <td className="mono">{clockOf(item.signed_at) || "—"}</td>
                <td>
                  <select
                    value={item.source === "mark" ? item.status : ""}
                    onChange={(event) => changeMark(item, event.target.value)}
                    disabled={busy.startsWith(`${item.participant_id}:`)}
                    aria-label={`${item.name} 的出勤裁定`}
                  >
                    {KINDS.map((kind) => (
                      <option key={kind.value || "auto"} value={kind.value}>
                        {kind.label}
                      </option>
                    ))}
                  </select>
                </td>
              </tr>
            ))}
            {data.members.length === 0 && (
              <tr>
                <td colSpan={5} className="signin-ledger-empty">
                  本场会议没有登记参会名单，无法形成台账。请在会议记录里先录入参会人员。
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {data.guests.length > 0 && (
        <div className="signin-ledger-guests">
          <p>列席 {data.guests.length} 人（不在应到名单，不计入出勤率）</p>
          <ul>
            {data.guests.map((guest) => (
              <li key={`${guest.name}-${guest.signed_at}`}>
                {guest.name}
                {guest.org_name ? ` · ${guest.org_name}` : ""}
                <span className="mono">{clockOf(guest.signed_at)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <p className="signin-ledger-notice">
        <Info size={13} /> {data.notice}
      </p>
    </div>
  );
}

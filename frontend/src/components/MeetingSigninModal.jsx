/**
 * 支部端「签到二维码」弹窗：展示动态码、复制链接、查看名单、换码/结束。
 *
 * 二维码带 60 秒动态签名，弹窗内自行倒计时刷新；长期投影请用「全屏投影」打开大屏页。
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowClockwise,
  CheckCircle,
  Copy,
  MonitorPlay,
  Prohibit,
  Table,
  Users,
} from "@phosphor-icons/react";
import { Modal } from "../components";
import { request } from "../api";
import { boardLink, makeQrDataUrl, signinLink } from "../signin-qr";
import { SigninLedgerPanel } from "./SigninLedgerPanel";

function clockOf(value) {
  const time = String(value || "").split("T")[1] || "";
  return time.slice(0, 5);
}

export function MeetingSigninModal({ record, onClose }) {
  const [data, setData] = useState(null);
  const [qr, setQr] = useState("");
  const [left, setLeft] = useState(60);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [hint, setHint] = useState("");
  const [tab, setTab] = useState("qr");
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const payload = await request(`/signin/m/${record.id}`);
      if (!alive.current) return;
      setData(payload);
      return payload;
    } catch (err) {
      if (alive.current) setError(err.message || "读取签到码失败");
      return null;
    }
  }, [record.id]);

  const refreshQr = useCallback(async (code) => {
    if (!code) return;
    try {
      const token = await request(`/signin/c/${code}/token`);
      if (!alive.current) return;
      const png = await makeQrDataUrl(signinLink(code, token.k), 420);
      if (!alive.current) return;
      setQr(png);
      setLeft(token.expires_in || 60);
    } catch (err) {
      if (alive.current) setError(err.message || "生成二维码失败");
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    (async () => {
      const payload = await load();
      if (payload?.code) await refreshQr(payload.code);
    })();
    return () => {
      alive.current = false;
    };
  }, [load, refreshQr]);

  useEffect(() => {
    if (!data?.code) return undefined;
    const timer = setInterval(() => {
      setLeft((value) => {
        if (value <= 1) {
          refreshQr(data.code);
          load();
          return 60;
        }
        return value - 1;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [data?.code, load, refreshQr]);

  async function act(action) {
    setBusy(action);
    setError("");
    try {
      const payload = await request(`/signin/m/${record.id}/${action}`, { method: "POST" });
      setData(payload);
      if (payload?.code) await refreshQr(payload.code);
      setHint(
        action === "reset" ? "已换新码，旧码立即失效" : action === "close" ? "签到已结束" : "签到已重新开放",
      );
    } catch (err) {
      setError(err.message || "操作失败");
    } finally {
      setBusy("");
    }
  }

  async function copy(text, label) {
    try {
      await navigator.clipboard.writeText(text);
      setHint(`已复制${label}`);
    } catch {
      setHint("复制失败，请手动选中链接复制");
    }
  }

  const signed = data?.signed ?? 0;
  const rosterSigned = data?.roster_signed ?? signed;
  const extra = Math.max(0, signed - rosterSigned);
  const expected = data?.expected || 0;
  const percent = expected ? Math.min(100, Math.round((rosterSigned / expected) * 100)) : 0;
  const closed = data?.enabled === false;
  const loopbackHost = ["", "localhost", "127.0.0.1", "0.0.0.0", "::1"].includes(
    window.location.hostname
  );

  return (
    <Modal title="活动签到" onClose={onClose} wide>
      <div className="signin-modal">
        <div className="signin-modal-head">
          <div>
            <h3>{data?.title || record.title}</h3>
            <p>
              签到码 <b>{data?.code || "—"}</b>
              {closed ? " · 已结束" : " · 进行中"}
            </p>
          </div>
          <div className="signin-modal-count">
            <b>{rosterSigned}</b>
            <span>/ {expected || "—"} 人</span>
          </div>
        </div>

        <div className="signin-modal-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "qr"}
            className={tab === "qr" ? "active" : ""}
            onClick={() => setTab("qr")}
          >
            <MonitorPlay size={15} /> 签到二维码
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "ledger"}
            className={tab === "ledger" ? "active" : ""}
            onClick={() => setTab("ledger")}
          >
            <Table size={15} /> 参会台账
          </button>
        </div>

        {tab === "ledger" ? (
          <SigninLedgerPanel meetingId={record.id} onHint={setHint} />
        ) : (
        <div className="signin-modal-body">
          <div className="signin-modal-qr">
            {qr ? (
              <img src={qr} alt="签到二维码" />
            ) : (
              <div className="signin-modal-qr-empty">正在生成二维码…</div>
            )}
            <div className={`signin-modal-timer ${left <= 10 ? "urgent" : ""}`}>
              {closed ? "签到已结束，二维码不可用" : `二维码 ${left} 秒后自动更新`}
            </div>
            {loopbackHost && (
              <p className="signin-modal-warn">
                当前二维码用的是本机地址，别人的手机扫码打不开。请改用局域网或域名地址打开本系统后再生成二维码。
              </p>
            )}
          </div>

          <div className="signin-modal-side">
            <div className="signin-modal-bar">
              <i style={{ width: `${percent}%` }} />
            </div>
            <p className="signin-modal-tip">
              大屏投影请点「全屏投影」，二维码会自动换码，截图转发无效。
            </p>

            <div className="signin-modal-actions">
              <button
                type="button"
                className="button secondary"
                onClick={() => window.open(boardLink(data?.code || ""), "_blank", "noopener")}
                disabled={!data?.code}
              >
                <MonitorPlay size={15} /> 全屏投影
              </button>
              <button
                type="button"
                className="button secondary"
                onClick={() => copy(signinLink(data?.code || ""), "签到链接")}
                disabled={!data?.code}
                title="当前动态码 1 分钟内有效，长期使用请投屏或让对方扫大屏"
              >
                <Copy size={15} /> 复制链接
              </button>
              <button
                type="button"
                className="button secondary"
                onClick={() => act("reset")}
                disabled={busy === "reset"}
              >
                <ArrowClockwise size={15} /> {busy === "reset" ? "换码中…" : "换新码"}
              </button>
              {closed ? (
                <button
                  type="button"
                  className="button secondary"
                  onClick={() => act("reopen")}
                  disabled={busy === "reopen"}
                >
                  <CheckCircle size={15} /> 重新开放
                </button>
              ) : (
                <button
                  type="button"
                  className="button secondary"
                  onClick={() => act("close")}
                  disabled={busy === "close"}
                >
                  <Prohibit size={15} /> {busy === "close" ? "结束中…" : "结束签到"}
                </button>
              )}
            </div>

            {error && <div className="signin-modal-error">{error}</div>}
            {hint && !error && <div className="signin-modal-hint">{hint}</div>}

            <div className="signin-modal-list">
              <div className="signin-modal-list-head">
                <Users size={15} /> 已签到 {rosterSigned} 人
                {extra > 0 && `（另有列席 ${extra} 人）`}
              </div>
              {data?.missing?.length > 0 && (
                <p className="signin-modal-missing">未签到：{data.missing.join("、")}</p>
              )}
              {data?.signins?.length ? (
                <ul>
                  {data.signins.map((item) => (
                    <li key={item.id}>
                      <span className="signin-modal-name">{item.name}</span>
                      {item.phone_tail && <span className="signin-modal-tail">…{item.phone_tail}</span>}
                      <span className="signin-modal-time">{clockOf(item.signed_at)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="signin-modal-empty">还没有人签到。把二维码投到屏幕上，党员扫码后这里会自动出现记录。</p>
              )}
            </div>
          </div>
        </div>
        )}
      </div>
    </Modal>
  );
}

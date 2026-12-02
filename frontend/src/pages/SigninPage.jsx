/**
 * 活动扫码签到。
 *
 * 两条路由共用本文件：
 * - `#/signin/{code}`        签到页：登录后自动识别本人 → 一键签到
 * - `#/signin/{code}/board`  大屏页：展示动态二维码 + 实时人数，按窗口自动换码
 *
 * 身份规则（防代签的关键）：**提交签到必须登录**，姓名与应到成员由后端按登录令牌
 * 反查，前端不传也不能传别人的 id。所以页面只做「你是谁」的展示与一次点击，
 * 不做名单点选——能点别人名字的入口本身就是代签漏洞。
 *
 * 动态签名 `k` 由后端按 60 秒窗口签发，前端只负责展示与倒计时；
 * 过期判定在服务端，前端提示文案按 HTTP 状态码映射，不依赖后端 detail。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowClockwise,
  CalendarBlank,
  CheckCircle,
  Clock,
  LockSimple,
  QrCode,
  SignIn,
  UserCircle,
  Users,
  WarningCircle,
} from "@phosphor-icons/react";
import { backend, clearSession, getSession, request, saveSession } from "../api";
import { makeQrDataUrl, signinLink } from "../signin-qr";

const STATUS_TEXT = {
  401: "请先登录后再签到",
  404: "签到码无效或已更换，请扫现场最新二维码",
  409: "本次签到已结束",
  410: "二维码已过期，请扫大屏当前显示的二维码",
};

function statusMessage(error) {
  return STATUS_TEXT[error?.status] || error?.message || "提交失败，请稍后重试";
}

function readTokenParam() {
  const hash = window.location.hash || "";
  const query = hash.includes("?") ? hash.split("?")[1] : "";
  return new URLSearchParams(query).get("k") || "";
}

function formatDate(value) {
  if (!value) return "";
  const parts = String(value).split("-");
  return parts.length === 3 ? `${parts[0]}年${Number(parts[1])}月${Number(parts[2])}日` : value;
}

function formatClock(value) {
  if (!value) return "";
  const time = String(value).split("T")[1] || "";
  return time.slice(0, 5);
}

function MeetingHead({ meeting }) {
  return (
    <div className="signin-head">
      <span className="signin-badge">组织生活签到</span>
      <h1>{meeting?.title || "活动签到"}</h1>
      <div className="signin-meta">
        {meeting?.org_name && <span>{meeting.org_name}</span>}
        <span>
          <CalendarBlank size={14} /> {formatDate(meeting?.held_on || meeting?.scheduled_on)}
        </span>
        {meeting?.host && (
          <span>
            <Users size={14} /> 主持 {meeting.host}
          </span>
        )}
      </div>
    </div>
  );
}

/* ==================== 登录卡（签到页内联） ==================== */
function SigninLogin({ meeting, onDone }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const username = String(form.get("username") || "").trim();
    const password = String(form.get("password") || "");
    if (!username || !password) {
      setError("请输入账号和密码");
      return;
    }
    setError("");
    setBusy(true);
    try {
      const session = await backend.login(username, password);
      saveSession(session);
      onDone(session);
    } catch (err) {
      clearSession();
      setError(err?.message || "账号或密码不正确");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="signin-card" onSubmit={submit}>
      <MeetingHead meeting={meeting} />
      <div className="signin-lock">
        <LockSimple size={18} weight="duotone" />
        <div>
          <b>请先登录，用于确认本人身份</b>
          <p>签到记录会绑定你的账号，别人无法替你签到。没有账号请联系支部管理员开通。</p>
        </div>
      </div>
      <label className="signin-field">
        <span>账号</span>
        <input name="username" placeholder="学号 / 工号 / 用户名" autoComplete="username" />
      </label>
      <label className="signin-field">
        <span>密码</span>
        <input
          name="password"
          type="password"
          placeholder="请输入密码"
          autoComplete="current-password"
        />
      </label>
      {error && (
        <div className="signin-error">
          <WarningCircle size={15} /> {error}
        </div>
      )}
      <button type="submit" className="signin-btn" disabled={busy}>
        {busy ? "登录中…" : (
          <>
            <SignIn size={16} /> 登录并签到
          </>
        )}
      </button>
      <p className="signin-foot">登录仅用于核对签到身份，不会记录其他操作。</p>
    </form>
  );
}

/* ==================== 签到页 ==================== */
function CheckinPage({ code }) {
  const [session, setSession] = useState(() => getSession());
  const [state, setState] = useState({ loading: true, error: "", data: null });
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState(null);
  const [formError, setFormError] = useState("");

  const signedIn = Boolean(session?.tokens?.access_token);

  const load = useCallback(async () => {
    const logged = Boolean(getSession()?.tokens?.access_token);
    setState((prev) => ({ ...prev, loading: !prev.data, error: "" }));
    try {
      const data = await request(`/signin/c/${code}${logged ? "/me" : ""}`);
      setState({ loading: false, error: "", data });
      if (logged && !data.self) setState({ loading: false, error: "无法识别当前账号身份", data });
    } catch (error) {
      setState({ loading: false, error: statusMessage(error), data: null });
    }
  }, [code]);

  useEffect(() => {
    load();
  }, [load]);

  const meeting = state.data?.meeting;
  const me = state.data?.self;

  async function submit() {
    setFormError("");
    setSubmitting(true);
    try {
      const data = await request(`/signin/c/${code}`, {
        method: "POST",
        body: JSON.stringify({ k: readTokenParam() }),
      });
      setResult(data);
      await load();
    } catch (error) {
      setFormError(statusMessage(error));
    } finally {
      setSubmitting(false);
    }
  }

  if (state.loading) {
    return (
      <div className="signin-shell">
        <div className="signin-card signin-loading">正在读取活动信息…</div>
      </div>
    );
  }

  if (state.error) {
    return (
      <div className="signin-shell">
        <div className="signin-card signin-blank">
          <WarningCircle size={44} weight="duotone" />
          <h2>无法签到</h2>
          <p>{state.error}</p>
          <button type="button" className="signin-btn" onClick={load}>
            <ArrowClockwise size={16} /> 重新读取
          </button>
        </div>
      </div>
    );
  }

  if (!signedIn) {
    return (
      <div className="signin-shell">
        <SigninLogin
          meeting={meeting}
          onDone={(next) => {
            setSession(next);
            setTimeout(load, 0);
          }}
        />
      </div>
    );
  }

  if (result) {
    return (
      <div className="signin-shell">
        <div className="signin-card signin-done">
          <CheckCircle size={56} weight="fill" />
          <h2>{result.duplicated ? "你已经签过到了" : result.message || "签到成功"}</h2>
          <p className="signin-done-who">
            <UserCircle size={16} /> {result.name}
          </p>
          <p className="signin-done-time">
            <Clock size={15} /> {formatClock(result.signed_at)}
          </p>
          <p className="signin-done-count">
            名单内已到 <b>{state.data?.roster_signed ?? result.signed}</b> /{" "}
            {state.data?.expected || "—"} 人
          </p>
          <p className="signin-done-hint">
            签到记录已提交到「{meeting?.org_name || "党支部"}」，无需其他操作。
          </p>
          <button
            type="button"
            className="signin-btn ghost"
            onClick={() => {
              clearSession();
              setSession(null);
              setResult(null);
              setTimeout(load, 0);
            }}
          >
            退出登录换个账号
          </button>
        </div>
      </div>
    );
  }

  const already = me?.signed;
  const offRoster = me && me.in_roster === false;

  return (
    <div className="signin-shell">
      <div className="signin-card">
        <MeetingHead meeting={meeting} />

        <div className="signin-me">
          <div className="signin-me-avatar">
            <UserCircle size={40} weight="duotone" />
          </div>
          <div className="signin-me-body">
            <div className="signin-me-name">
              {me?.name || "—"}
              <em>{already ? "已签到" : offRoster ? "列席" : "应到成员"}</em>
            </div>
            <p className="signin-me-sub">
              账号 {me?.username || "—"}
              {already && me?.signed_at ? ` · 签到时间 ${formatClock(me.signed_at)}` : ""}
            </p>
          </div>
        </div>

        {offRoster && (
          <div className="signin-note">
            <WarningCircle size={15} />
            你不在本次应到名单内。继续签到会以「列席」记录，不计入应到人数。
          </div>
        )}

        {formError && (
          <div className="signin-error">
            <WarningCircle size={15} /> {formError}
          </div>
        )}

        <button
          type="button"
          className="signin-btn"
          onClick={submit}
          disabled={submitting || already || state.data.enabled === false}
        >
          {already
            ? "你已签到，无需重复"
            : state.data.enabled === false
              ? "本次签到已结束"
              : submitting
                ? "提交中…"
                : offRoster
                  ? "以列席身份签到"
                  : "确认签到"}
        </button>

        <p className="signin-foot">
          名单内已到 <b>{state.data.roster_signed ?? state.data.signed}</b> /{" "}
          {state.data.expected || "—"} 人
          {state.data.signed > (state.data.roster_signed ?? 0) &&
            `（另有列席 ${state.data.signed - (state.data.roster_signed ?? 0)} 人）`}
        </p>
        <button
          type="button"
          className="signin-link"
          onClick={() => {
            clearSession();
            setSession(null);
            setResult(null);
            setTimeout(load, 0);
          }}
        >
          不是我？退出并换个账号
        </button>
      </div>
    </div>
  );
}

/* ==================== 大屏页 ==================== */
function BoardPage({ code }) {
  const [state, setState] = useState({ loading: true, error: "", data: null });
  const [image, setImage] = useState("");
  const [left, setLeft] = useState(60);
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const data = await request(`/signin/c/${code}/token`);
      if (!alive.current) return;
      const png = await makeQrDataUrl(signinLink(code, data.k), 480);
      if (!alive.current) return;
      setState({ loading: false, error: "", data });
      setImage(png);
      setLeft(data.expires_in || 60);
    } catch (error) {
      if (alive.current) setState({ loading: false, error: statusMessage(error), data: null });
    }
  }, [code]);

  useEffect(() => {
    alive.current = true;
    load();
    return () => {
      alive.current = false;
    };
  }, [load]);

  useEffect(() => {
    const timer = setInterval(() => {
      setLeft((value) => {
        if (value <= 1) {
          load();
          return 60;
        }
        return value - 1;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [load]);

  const meeting = state.data?.meeting;
  const signed = state.data?.signed ?? 0;
  const expected = state.data?.expected || 0;
  const percent = expected ? Math.min(100, Math.round((signed / expected) * 100)) : 0;

  if (state.loading) {
    return <div className="board-shell">正在读取签到码…</div>;
  }
  if (state.error) {
    return (
      <div className="board-shell">
        <div className="signin-blank">
          <WarningCircle size={52} weight="duotone" />
          <h2>无法展示签到码</h2>
          <p>{state.error}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="board-shell">
      <div className="board-head">
        <span className="signin-badge">组织生活签到</span>
        <h1>{meeting?.title}</h1>
        <p>
          {meeting?.org_name} · {formatDate(meeting?.held_on || meeting?.scheduled_on)}
        </p>
      </div>

      <div className="board-main">
        <div className="board-code">
          {image ? <img src={image} alt="签到二维码" /> : <QrCode size={200} weight="duotone" />}
          <div className="board-refresh">
            <span className={`board-dot ${left <= 10 ? "urgent" : ""}`} />
            二维码 {left} 秒后更新
          </div>
        </div>

        <div className="board-stats">
          <div className="board-count">
            <b>{signed}</b>
            <span>/ {expected || "—"} 已签到</span>
          </div>
          <div className="board-bar">
            <i style={{ width: `${percent}%` }} />
          </div>
          <p className="board-tip">
            请用手机扫描左侧二维码签到
            <br />
            <small>扫码后需登录本人账号，一人一签，不能代签</small>
            <br />
            <small>二维码每 60 秒自动更新，截图转发无效</small>
          </p>
          {state.data.enabled === false && (
            <div className="board-closed">本次签到已结束</div>
          )}
        </div>
      </div>
    </div>
  );
}

export function SigninScreen({ code, board }) {
  const normalized = useMemo(() => String(code || "").toUpperCase(), [code]);
  return board ? <BoardPage code={normalized} /> : <CheckinPage code={normalized} />;
}

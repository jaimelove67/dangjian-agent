/**
 * 党费缴纳台账。
 *
 * 两种形态共用一份数据接口：
 * - 管理视图（party_fee.query）：按月看各支部应缴/已缴/未缴、登记与导入、催缴、导出；
 * - 本人视图（party_fee.self）：只看自己的缴纳记录与本月状态。
 *
 * 口径提醒（改之前先读）：系统只登记实缴，不推算应缴金额；"进度"按人数算，
 * 不是按金额算。学生党员与教工党员金额不同，但都算一个人。
 */
import { useCallback, useEffect, useState } from "react";
import {
  ArrowsClockwise,
  Bell,
  ChartBar,
  CheckCircle,
  DownloadSimple,
  MagnifyingGlass,
  Plus,
  Trash,
  UploadSimple,
  WarningCircle,
} from "@phosphor-icons/react";
import { IS_LIVE, backend } from "../api";
import {
  Badge,
  Empty,
  ErrorBox,
  Field,
  Loading,
  Modal,
  PageHeader,
  StatCard,
  SuccessNote,
  Tabs,
  downloadBlob,
} from "../components";
import { useApp } from "../app-context";
import { useStore } from "../store";

const METHODS = ["现金", "微信", "支付宝", "银行代扣", "转账", "其他"];

function thisMonth() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
}

function money(value) {
  const number = Number(value || 0);
  return number.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function percent(value) {
  return `${Math.round(Number(value || 0) * 1000) / 10}%`;
}

export function PartyFee() {
  const { session } = useApp();
  const permissions = session?.permissions || [];
  const canManage = permissions.includes("party_fee.query");
  return canManage ? <ManageView /> : <SelfView />;
}

// ==================== 管理视图 ====================
function ManageView() {
  const { notify } = useStore();
  const [period, setPeriod] = useState(thisMonth());
  const [status, setStatus] = useState("");
  const [keyword, setKeyword] = useState("");
  const [orgUnitId, setOrgUnitId] = useState("");
  const [overview, setOverview] = useState(null);
  const [roster, setRoster] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState("");
  const [hint, setHint] = useState("");
  const [entry, setEntry] = useState(null); // 登记弹窗
  const [importer, setImporter] = useState(null); // 导入弹窗
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [source, setSource] = useState(null); // 外部数据源状态（null=还没查）
  const [syncer, setSyncer] = useState(false); // 同步弹窗
  const [syncPreview, setSyncPreview] = useState(null);

  // 数据源是否启用由后端告知：未配置时页面不出现「从数据源同步」，避免点了必然报错
  useEffect(() => {
    if (!IS_LIVE) return;
    backend
      .partyFeeSource()
      .then(setSource)
      .catch(() => setSource({ enabled: false }));
  }, []);

  const load = useCallback(async () => {
    if (!IS_LIVE) return;
    setLoading(true);
    setError(null);
    try {
      const [summary, people] = await Promise.all([
        backend.partyFeeOverview(period),
        backend.partyFeeRoster({ period, orgUnitId, status, keyword }),
      ]);
      setOverview(summary);
      setRoster(people);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [period, orgUnitId, status, keyword]);

  useEffect(() => {
    load();
  }, [load]);

  const totals = overview?.totals || { expected: 0, paid: 0, unpaid: 0, amount: "0.00", coverage: 0 };
  const items = roster?.items || [];

  async function remind() {
    setBusy("remind");
    setHint("");
    try {
      const result = await backend.partyFeeRemind({ period, org_unit_id: orgUnitId });
      setHint(
        result.sent
          ? `已向 ${result.sent} 人发送站内提醒${result.skipped ? `，${result.skipped} 人未关联账号需线下通知` : ""}`
          : "该范围内没有需要催缴的人员",
      );
      notify?.(result.message || "催缴完成");
    } catch (err) {
      setHint(err.message || "催缴失败");
    } finally {
      setBusy("");
    }
  }

  async function exportLedger() {
    setBusy("export");
    try {
      const blob = await backend.partyFeeExport(period);
      downloadBlob(blob, `党费台账-${period}.csv`);
    } catch (err) {
      setHint(err.message || "导出失败");
    } finally {
      setBusy("");
    }
  }

  async function downloadTemplate() {
    try {
      const blob = await backend.partyFeeTemplate();
      downloadBlob(blob, "党费缴纳清单模板.csv");
    } catch (err) {
      setHint(err.message || "模板下载失败");
    }
  }

  async function runImport(dryRun) {
    if (!file) {
      setHint("请先选择清单文件（.csv 或 .xlsx）");
      return;
    }
    setBusy(dryRun ? "check" : "import");
    setHint("");
    try {
      const result = await backend.partyFeeImport({ file, dryRun });
      setPreview(result);
      if (!dryRun) {
        setHint(`导入完成：新增 ${result.created} 条，更新 ${result.updated} 条，失败 ${result.failed} 条`);
        setImporter(null);
        setFile(null);
        setPreview(null);
        await load();
      }
    } catch (err) {
      setHint(err.message || "导入失败");
    } finally {
      setBusy("");
    }
  }

  async function runSync(dryRun) {
    setBusy(dryRun ? "sync-check" : "sync");
    setHint("");
    try {
      const result = await backend.partyFeeSync({ period, dryRun });
      setSyncPreview(result);
      if (!dryRun) {
        setHint(
          `同步完成：新增 ${result.created} 条，更新 ${result.updated} 条，失败 ${result.failed} 条`,
        );
        setSyncer(false);
        setSyncPreview(null);
        await load();
      }
    } catch (err) {
      // 502/409 都是「数据源不可用」，原文提示比"同步失败"有用
      setHint(err.message || "同步失败");
    } finally {
      setBusy("");
    }
  }

  async function cancelRecord(item) {
    setBusy(item.profile_id);
    setHint("");
    try {
      await backend.partyFeeCancel(item.profile_id, period);
      setHint(`已撤销 ${item.name} ${period} 的缴纳记录`);
      await load();
    } catch (err) {
      setHint(err.message || "撤销失败");
    } finally {
      setBusy("");
    }
  }

  if (!IS_LIVE)
    return (
      <div className="page">
        <PageHeader title="党费缴纳" subtitle="按月登记实缴、查看未缴名单" />
        <Empty title="演示模式不提供党费台账" hint="连接后端（live 模式）后可按月登记与导出" />
      </div>
    );

  return (
    <div className="page">
      <PageHeader
        title="党费缴纳"
        subtitle={`${overview?.scope_label || "本支部"} · 只登记实缴金额，进度按在册党员人数计算`}
        action={
          <div className="page-header-actions">
            {source?.enabled && (
              <button className="button secondary" onClick={() => setSyncer(true)}>
                <ArrowsClockwise size={16} /> 从数据源同步
              </button>
            )}
            <button className="button secondary" onClick={() => setImporter(true)}>
              <UploadSimple size={16} /> 导入清单
            </button>
            <button className="button secondary" onClick={downloadTemplate}>
              <DownloadSimple size={16} /> 模板
            </button>
            <button className="button secondary" onClick={exportLedger} disabled={busy === "export"}>
              <DownloadSimple size={16} /> 导出台账
            </button>
            <button className="button" onClick={remind} disabled={busy === "remind" || !totals.unpaid}>
              <Bell size={16} /> 催缴未缴（{totals.unpaid}）
            </button>
          </div>
        }
      />

      {hint && <SuccessNote>{hint}</SuccessNote>}
      {error && <ErrorBox error={error} retry={load} />}

      <div className="stats-grid">
        <StatCard icon={ChartBar} color="red" label="应缴人数" value={totals.expected} unit="人" note="预备党员+正式党员" />
        <StatCard icon={CheckCircle} color="green" label="已缴人数" value={totals.paid} unit="人" note={`覆盖率 ${percent(totals.coverage)}`} />
        <StatCard icon={WarningCircle} color="orange" label="未缴人数" value={totals.unpaid} unit="人" note="可一键催缴" />
        <StatCard icon={ChartBar} color="blue" label="实缴金额" value={money(totals.amount)} unit="元" note="仅统计已登记" />
      </div>

      <div className="table-toolbar">
        <label className="inline-field">
          月份
          <input type="month" value={period} onChange={(event) => setPeriod(event.target.value)} />
        </label>
        <label className="inline-field">
          支部
          <select value={orgUnitId} onChange={(event) => setOrgUnitId(event.target.value)}>
            <option value="">全部（本人管理范围）</option>
            {(overview?.orgs || []).map((org) => (
              <option key={org.org_unit_id} value={org.org_unit_id}>
                {org.org_name}
              </option>
            ))}
          </select>
        </label>
        <label className="inline-field search">
          <MagnifyingGlass size={15} />
          <input
            placeholder="按姓名筛选"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
          />
        </label>
        <button className="text-button" onClick={load} disabled={loading}>
          <ArrowsClockwise size={15} /> 刷新
        </button>
      </div>

      <Tabs
        items={[
          { id: "", label: "全部" },
          { id: "unpaid", label: `未缴（${totals.unpaid}）` },
          { id: "paid", label: `已缴（${totals.paid}）` },
        ]}
        active={status}
        onChange={setStatus}
        compact
      />

      {loading && !roster ? (
        <Loading />
      ) : items.length === 0 ? (
        <Empty
          title={status === "unpaid" ? "该月没有未缴人员" : "该月还没有应缴人员"}
          hint="应缴范围是预备党员与正式党员；先确认名册里已有党员档案"
        />
      ) : (
        <div className="table-scroll">
          <table className="member-table">
            <thead>
              <tr>
                <th>姓名</th>
                <th>所属支部</th>
                <th>阶段</th>
                <th>状态</th>
                <th>金额（元）</th>
                <th>缴纳日期</th>
                <th>方式</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.profile_id}>
                  <td>{item.name}</td>
                  <td className="org-cell">{item.org_name}</td>
                  <td>{item.stage_label}</td>
                  <td>
                    <Badge tone={item.status === "paid" ? "success" : "warning"}>
                      {item.status === "paid" ? "已缴" : "未缴"}
                    </Badge>
                  </td>
                  <td className="numeric">{item.amount || "—"}</td>
                  <td className="mono">{item.paid_at ? item.paid_at.slice(0, 10) : "—"}</td>
                  <td>{item.method || "—"}</td>
                  <td>
                    <div className="row-actions">
                      <button
                        className="text-button link"
                        onClick={() =>
                          setEntry({
                            profile_id: item.profile_id,
                            name: item.name,
                            amount: item.amount || "",
                            method: item.method || "现金",
                            paid_at: item.paid_at ? item.paid_at.slice(0, 10) : "",
                            note: "",
                          })
                        }
                      >
                        {item.status === "paid" ? "修改" : <><Plus size={13} /> 登记</>}
                      </button>
                      {item.status === "paid" && (
                        <button
                          className="text-button danger"
                          onClick={() => cancelRecord(item)}
                          disabled={busy === item.profile_id}
                        >
                          <Trash size={13} /> 撤销
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <p className="inline-note">
        台账只回答"这个月谁交了、交了多少"。党费标准按人员类别与工资档次确定，各校口径不同，系统不代为计算；金额留空或填 0 也计入已缴人数。
      </p>

      {entry && (
        <EntryModal
          entry={entry}
          period={period}
          onClose={() => setEntry(null)}
          onSaved={async (message) => {
            setEntry(null);
            setHint(message);
            await load();
          }}
        />
      )}

      {importer && (
        <Modal title="导入党费清单" onClose={() => setImporter(null)}>
          <p className="inline-note">
            支持 .csv 与 .xlsx。表头需包含「姓名 / 月份 / 金额」，组织填支部全称可消除同名歧义。
            重复导入同一个人同一月份会更新原记录，不会新增第二条。
          </p>
          <Field label="选择文件" required>
            <input
              type="file"
              accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={(event) => {
                setFile(event.target.files?.[0] || null);
                setPreview(null);
              }}
            />
          </Field>
          {preview && <ImportPreview data={preview} />}
          <div className="modal-actions">
            <button className="button secondary" onClick={() => setImporter(null)}>
              取消
            </button>
            <button className="button secondary" onClick={() => runImport(true)} disabled={busy === "check"}>
              {busy === "check" ? "预检中…" : "预检"}
            </button>
            <button
              className="button"
              onClick={() => runImport(false)}
              disabled={busy === "import" || preview?.failed === preview?.total}
            >
              {busy === "import" ? "导入中…" : "确认导入"}
            </button>
          </div>
        </Modal>
      )}

      {syncer && (
        <Modal title="从数据源同步" onClose={() => setSyncer(false)}>
          {/* .inline-note 是 display:flex，内联标签会被拆成独立列把文字挤成窄条，故拼成整串 */}
          <p className="inline-note">
            {`将向已配置的党费数据源拉取 ${period} 的缴纳明细。口径与文件导入一致：同一人同一月只保留一条，重复同步是更新而不是新增。`}
          </p>
          <p className="inline-note">
            建议先预检再落库。数据源未配置或连不上时会明确报错，不会用空结果覆盖本月台账。
          </p>
          {syncPreview && <ImportPreview data={syncPreview} />}
          <div className="modal-actions">
            <button className="button secondary" onClick={() => setSyncer(false)}>
              取消
            </button>
            <button
              className="button secondary"
              onClick={() => runSync(true)}
              disabled={busy === "sync-check"}
            >
              {busy === "sync-check" ? "拉取中…" : "预检"}
            </button>
            <button
              className="button"
              onClick={() => runSync(false)}
              disabled={busy === "sync" || !syncPreview}
              title={syncPreview ? "" : "请先预检"}
            >
              {busy === "sync" ? "同步中…" : "确认同步"}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

/** 导入/同步共用的预检结果：同一份口径，不写两套渲染。 */
function ImportPreview({ data }) {
  return (
    <div className="import-preview">
      <p>
        共 {data.total} 行：新增 {data.created}、更新 {data.updated}、失败 {data.failed}
      </p>
      {data.errors?.length > 0 && (
        <ul className="import-errors">
          {data.errors.slice(0, 8).map((item) => (
            <li key={`${item.row_no}-${item.name}`}>
              第 {item.row_no} 行 {item.name || ""}：{item.reason}
            </li>
          ))}
        </ul>
      )}
      {data.preview?.length > 0 && (
        <div className="table-scroll">
          <table className="member-table">
            <thead>
              <tr>
                <th>行</th>
                <th>姓名</th>
                <th>支部</th>
                <th>月份</th>
                <th>金额</th>
                <th>动作</th>
              </tr>
            </thead>
            <tbody>
              {data.preview.map((row) => (
                <tr key={`${row.row_no}-${row.name}`}>
                  <td>{row.row_no}</td>
                  <td>{row.name}</td>
                  <td className="org-cell">{row.org_name}</td>
                  <td>{row.period}</td>
                  <td className="numeric">{row.amount}</td>
                  <td>{row.action}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function EntryModal({ entry, period, onClose, onSaved }) {
  const [form, setForm] = useState({
    amount: entry.amount || "",
    paid_at: entry.paid_at || "",
    method: entry.method || "现金",
    note: entry.note || "",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit() {
    setBusy(true);
    setError("");
    try {
      const result = await backend.partyFeeRecord({
        profile_id: entry.profile_id,
        period,
        amount: form.amount,
        paid_at: form.paid_at || null,
        method: form.method,
        note: form.note,
      });
      onSaved(`${result.name} ${period} 党费已${result.created ? "登记" : "更新"}：${result.amount} 元`);
    } catch (err) {
      setError(err.message || "登记失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={`登记党费 · ${entry.name}`} onClose={onClose}>
      <p className="inline-note">月份固定为 {period} 起所选月份，一人一月只保留一条记录。</p>
      <Field label="金额（元）" required>
        <input
          value={form.amount}
          inputMode="decimal"
          placeholder="例如 0.20 或 15.00"
          onChange={(event) => setForm({ ...form, amount: event.target.value })}
        />
      </Field>
      <Field label="缴纳日期">
        <input
          type="date"
          value={form.paid_at}
          onChange={(event) => setForm({ ...form, paid_at: event.target.value })}
        />
      </Field>
      <Field label="缴纳方式">
        <select value={form.method} onChange={(event) => setForm({ ...form, method: event.target.value })}>
          {METHODS.map((item) => (
            <option key={item} value={item}>
              {item}
            </option>
          ))}
        </select>
      </Field>
      <Field label="备注">
        <input
          value={form.note}
          maxLength={200}
          onChange={(event) => setForm({ ...form, note: event.target.value })}
        />
      </Field>
      {error && <div className="form-error">{error}</div>}
      <div className="modal-actions">
        <button className="button secondary" onClick={onClose}>
          取消
        </button>
        <button className="button" onClick={submit} disabled={busy || !form.amount}>
          {busy ? "保存中…" : "保存"}
        </button>
      </div>
    </Modal>
  );
}

// ==================== 本人视图 ====================
function SelfView() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    if (!IS_LIVE) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setData(await backend.partyFeeMine());
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (!IS_LIVE)
    return (
      <div className="page">
        <PageHeader title="我的党费" subtitle="查看本人缴纳记录" />
        <Empty title="演示模式不提供党费台账" hint="连接后端（live 模式）后可查看本人记录" />
      </div>
    );

  if (loading) return <Loading />;
  if (error) return <ErrorBox error={error} retry={load} />;

  const profile = data?.profile;
  const items = data?.items || [];
  const paidThisMonth = data?.current_paid;

  return (
    <div className="page">
      <PageHeader
        title="我的党费"
        subtitle={profile ? `${profile.name} · ${profile.org_name}` : "本人缴纳记录"}
      />
      {!profile ? (
        <Empty title="尚未关联党员档案" hint={data?.message} />
      ) : (
        <>
          <div className="stats-grid">
            <StatCard
              icon={paidThisMonth ? CheckCircle : WarningCircle}
              color={paidThisMonth ? "green" : "orange"}
              label={`${data.current_period} 状态`}
              value={paidThisMonth ? "已缴" : "未登记"}
              unit=""
              note={profile.payable ? "预备党员/正式党员按月缴纳" : "尚未成为党员，暂不缴纳"}
            />
            <StatCard icon={ChartBar} color="blue" label="已登记月份" value={items.length} unit="个月" note="近 24 个月记录" />
          </div>
          {items.length === 0 ? (
            <Empty title="还没有缴纳记录" hint="支部登记后会在这里显示；如已缴纳请联系支部核对" />
          ) : (
            <div className="table-scroll">
              <table className="member-table">
                <thead>
                  <tr>
                    <th>月份</th>
                    <th>金额（元）</th>
                    <th>缴纳日期</th>
                    <th>方式</th>
                    <th>备注</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((item) => (
                    <tr key={item.period}>
                      <td>{item.period}</td>
                      <td className="numeric">{item.amount}</td>
                      <td className="mono">{item.paid_at ? item.paid_at.slice(0, 10) : "—"}</td>
                      <td>{item.method || "—"}</td>
                      <td>{item.note || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="inline-note">
            这里只显示本人记录。如对金额或月份有疑问，请联系所在支部核对，系统不代为修改。
          </p>
        </>
      )}
    </div>
  );
}

import { useEffect, useMemo, useRef, useState } from "react";
import {
  DownloadSimple,
  UploadSimple,
  CheckCircle,
  WarningCircle,
} from "@phosphor-icons/react";
import { platformIdentityApi as api } from "../platform-identity-api";
import { Badge, ErrorBox, Field, Modal, downloadBlob } from "../components";
import { accountRoleLabel } from "../roles";

/**
 * 按名单批量开通本人账号。
 *
 * 只做「名单 → 账号」这一步：人员档案须先在「党员档案」导入，本对话框按姓名
 * （必要时加组织）匹配档案并绑定。预检与执行走同一个接口，区别只在 dry_run，
 * 因此预检看到的逐行结果就是执行时的结果，不会因为两次校验口径不同而踩空。
 */
export function BulkAccountDialog({ tenantId, tenantName, onClose, onDone }) {
  const [file, setFile] = useState(null);
  const [defaultPassword, setDefaultPassword] = useState("");
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(null); // "preview" | "commit" | null
  const [error, setError] = useState(null);
  const resultRef = useRef(null);

  // 预检/执行后把结果滚进可视区：弹窗高度受限，结果表往往在按钮下方。
  useEffect(() => {
    if (report) resultRef.current?.scrollIntoView({ block: "nearest" });
  }, [report]);

  const pending = useMemo(
    () => (report?.rows || []).filter((row) => row.status === "预检通过").length,
    [report],
  );

  // 汇总写成一整串文本：.inline-note 是 flex 容器，多段节点会被拆成多列显示。
  const scopeNote = `名单按姓名匹配「${tenantName || "本校"}」已有的党员档案，只开通账号并绑定本人档案，不改阶段、不导材料；已有账号的人员自动跳过，因此修正清单后可以重复执行。`;

  const summary = useMemo(() => {
    if (!report) return "";
    if (report.dry_run) {
      const tail =
        pending > 0
          ? "确认无误后点「执行开通」；执行后本清单仍可重复上传，已有账号会跳过。"
          : "没有可开通的行，请按说明列修正清单后重新预检。";
      return `预检结果：共 ${report.total} 行，可开通 ${pending} 行，已存在跳过 ${report.skipped} 行，失败 ${report.failed} 行。${tail}`;
    }
    return `执行结果：共 ${report.total} 行，已创建 ${report.created} 个账号，已存在跳过 ${report.skipped} 行，失败 ${report.failed} 行。失败的行走「新增账号」逐条处理。`;
  }, [report, pending]);

  function pick(next) {
    setFile(next);
    setReport(null);
    setError(null);
  }

  async function run(dryRun) {
    setError(null);
    if (!file) {
      setError(new Error("请先选择按模板填写的 .xlsx 清单。"));
      return;
    }
    if (defaultPassword && defaultPassword.length < 8) {
      setError(new Error("统一初始密码至少 8 位；清单里已逐人填写密码时可留空。"));
      return;
    }
    setBusy(dryRun ? "preview" : "commit");
    try {
      const data = await api.bulkCreateUsers(tenantId, {
        file,
        defaultPassword,
        dryRun,
      });
      setReport(data);
      if (!dryRun) onDone?.();
    } catch (exc) {
      setError(exc);
    } finally {
      setBusy(null);
    }
  }

  async function downloadTemplate() {
    setError(null);
    try {
      const blob = await api.bulkUserTemplate();
      downloadBlob(blob, "批量开户清单.xlsx");
    } catch (exc) {
      setError(exc);
    }
  }

  return (
    <Modal title="按名单批量开通账号" wide onClose={() => !busy && onClose()}>
      {error && <ErrorBox error={error} />}
      <p className="inline-note">{scopeNote}</p>
      <div className="form-grid">
        <Field label="开户清单" required full>
          <input
            type="file"
            accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            onChange={(e) => pick(e.target.files?.[0] || null)}
          />
          <small>
            列：姓名、组织、登录账号、角色、初始密码。登录账号留空时用档案里的身份证号。
          </small>
        </Field>
        <Field label="统一初始密码" full>
          <input
            type="password"
            autoComplete="new-password"
            minLength={8}
            maxLength={72}
            value={defaultPassword}
            onChange={(e) => setDefaultPassword(e.target.value)}
            placeholder="清单未逐人填写密码时使用，至少 8 位"
          />
          <small>
            系统没有「首次登录强制改密」，初始密码须线下告知本人并提醒尽快修改。
          </small>
        </Field>
      </div>
      <div className="modal-actions">
        <button
          type="button"
          className="button secondary"
          onClick={downloadTemplate}
          disabled={!!busy}
        >
          <DownloadSimple size={16} />
          下载模板
        </button>
        <button
          type="button"
          className="button secondary"
          onClick={() => run(true)}
          disabled={!!busy || !file}
        >
          <UploadSimple size={16} />
          {busy === "preview" ? "预检中…" : "预检"}
        </button>
        <button
          type="button"
          className="button primary"
          onClick={() => run(false)}
          disabled={!!busy || !file || pending === 0}
        >
          {busy === "commit"
            ? "开通中…"
            : `执行开通${pending ? `（${pending} 人）` : ""}`}
        </button>
      </div>

      {report && (
        <div ref={resultRef}>
          <p className="inline-note">{summary}</p>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  {["行号", "姓名", "登录账号", "角色", "结果", "说明"].map((t) => (
                    <th key={t}>{t}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {report.rows.map((row) => (
                  <tr key={row.row_no}>
                    <td>{row.row_no}</td>
                    <td>{row.name || "—"}</td>
                    <td>{row.username || "—"}</td>
                    <td>{accountRoleLabel(row) || "—"}</td>
                    <td>
                      <Badge
                        tone={
                          row.status === "已创建" || row.status === "预检通过"
                            ? "green"
                            : row.status === "已存在跳过"
                              ? "orange"
                              : "red"
                        }
                      >
                        {row.status === "已创建" || row.status === "预检通过" ? (
                          <CheckCircle size={14} />
                        ) : (
                          <WarningCircle size={14} />
                        )}
                        {row.status}
                      </Badge>
                    </td>
                    <td>{row.detail || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Modal>
  );
}

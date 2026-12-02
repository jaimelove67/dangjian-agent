import { Badge } from "../../components";

const TONE = {
  ok: "green",
  overdue: "red",
  invalid: "red",
  pending: "orange",
  unknown: "orange",
  info: "blue",
};

/**
 * 录入即时体检面板。
 * 只显示系统按日期核算的结果，提示口径以组织规定和档案原件为准。
 */
export function EligibilityChecks({ title = "录入体检", note, checks = [] }) {
  if (!checks.length) return null;
  return (
    <div className="eligibility-checks" role="status" aria-live="polite">
      <div className="eligibility-checks-head">
        <strong>{title}</strong>
        <small>
          {note || "按档案出生年月与填写日期实时核算，仅供核对，不替代组织决定"}
        </small>
      </div>
      <div className="development-policy-checks">
        {checks.map((check) => (
          <div className="development-policy-check" key={check.key}>
            <div>
              <span>{check.title}</span>
              <Badge tone={TONE[check.status] || "blue"}>{check.label}</Badge>
            </div>
            <p>{check.message}</p>
          </div>
        ))}
      </div>
    </div>
  );
}

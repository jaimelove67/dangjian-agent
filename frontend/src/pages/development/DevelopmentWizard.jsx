import { ArrowRight } from "@phosphor-icons/react";
import { Badge } from "../../components";
import { DEVELOPMENT_STEP_GROUPS } from "./model";

export function DevelopmentWizard({
  stage,
  stageJoinedOn,
  earliest,
  remainingDays,
  nextAction,
  steps,
  shortcuts,
  policyChecks = {},
  onShortcut,
}) {
  const stageIndex = Math.max(0, DEVELOPMENT_STEP_GROUPS.indexOf(stage));
  const policyRows = [];
  if (stageIndex <= 3 && policyChecks.talk_within_one_month) {
    policyRows.push({
      title: "1个月内谈话",
      ...policyChecks.talk_within_one_month,
    });
  }
  if (
    stageIndex >= 1 &&
    stageIndex <= 3 &&
    policyChecks.quarterly_report &&
    policyChecks.quarterly_report.status !== "not_applicable"
  ) {
    policyRows.push({
      title: "每季度思想汇报",
      ...policyChecks.quarterly_report,
    });
  }
  if (
    stageIndex >= 1 &&
    stageIndex <= 3 &&
    policyChecks.semi_annual_review &&
    policyChecks.semi_annual_review.status !== "not_applicable"
  ) {
    policyRows.push({
      title: "每半年考察",
      ...policyChecks.semi_annual_review,
    });
  }
  if (stageIndex >= 2 && stageIndex <= 3 && policyChecks.publicity_five_workdays) {
    policyRows.push({
      title: `公示5个工作日${
        policyChecks.publicity_five_workdays.hard_gate ? "（硬控）" : ""
      }`,
      ...policyChecks.publicity_five_workdays,
    });
  }
  if (
    stageIndex === 2 &&
    policyChecks.upper_pre_review_within_one_month &&
    policyChecks.upper_pre_review_within_one_month.status !== "not_applicable"
  ) {
    policyRows.push({
      title: "预审1个月内",
      ...policyChecks.upper_pre_review_within_one_month,
    });
  }
  if (
    stageIndex === 2 &&
    policyChecks.application_form_checklist &&
    policyChecks.application_form_checklist.status !== "not_applicable"
  ) {
    policyRows.push({
      title: "志愿书19项核对",
      ...policyChecks.application_form_checklist,
    });
  }
  if (
    stageIndex >= 1 &&
    stageIndex <= 3 &&
    policyChecks.secondary_review &&
    policyChecks.secondary_review.status !== "not_applicable"
  ) {
    policyRows.push({
      title: `二级审议与组织员签字${
        policyChecks.secondary_review.hard_gate ? "（硬控）" : ""
      }`,
      ...policyChecks.secondary_review,
    });
  }
  if (
    stageIndex === 3 &&
    policyChecks.transfer_application &&
    policyChecks.transfer_application.status !== "not_applicable"
  ) {
    policyRows.push({
      title: "转正申请提前一周",
      ...policyChecks.transfer_application,
    });
  }
  const policyTone = (status) =>
    ({
      ok: "green",
      overdue: "red",
      invalid: "red",
      pending: "orange",
      unknown: "orange",
      manual: "blue",
    })[status] || "blue";
  return (
    <div className="development-wizard">
      <div className="development-wizard-summary">
        <div>
          <span>当前阶段</span>
          <strong>{stage || "未登记"}</strong>
        </div>
        <div>
          <span>进入阶段</span>
          <strong>{stageJoinedOn || "未登记"}</strong>
        </div>
        <div>
          <span>下一办理</span>
          <strong>{nextAction || "按组织程序办理"}</strong>
        </div>
        <div>
          <span>最早可办理</span>
          <strong>
            {earliest
              ? remainingDays > 0
                ? `${earliest}（还需 ${remainingDays} 天）`
                : `${earliest}（已满足）`
              : "无固定间隔"}
          </strong>
        </div>
      </div>
      {shortcuts.length > 0 && (
        <div className="development-wizard-shortcuts">
          <span>当前缺项</span>
          {shortcuts.map((shortcut) => (
            <button
              type="button"
              className="button secondary"
              key={shortcut.label}
              onClick={() => onShortcut(shortcut)}
            >
              {shortcut.label}
              <ArrowRight size={13} />
            </button>
          ))}
        </div>
      )}
      {policyRows.length > 0 && (
        <div className="development-policy-checks">
          {policyRows.map((row) => (
            <div className="development-policy-check" key={row.title}>
              <div>
                <span>{row.title}</span>
                <Badge tone={policyTone(row.status)}>{row.label}</Badge>
              </div>
              <p>{row.message}</p>
            </div>
          ))}
        </div>
      )}
      <div className="development-step-groups">
        {DEVELOPMENT_STEP_GROUPS.map((group, groupIndex) => {
          const groupSteps = steps.filter((step) => step.group === groupIndex);
          const done = groupSteps.filter((step) => step.state === "done").length;
          return (
            <details
              className="development-step-group"
              key={group}
              open={groupIndex === stageIndex}
            >
              <summary>
                <span>{group}</span>
                <small>
                  {done}/{groupSteps.length} 已具备
                </small>
              </summary>
              <ol>
                {groupSteps.map((step) => (
                  <li key={step.no} className={`step-${step.state}`}>
                    <span className="development-step-no">{step.no}</span>
                    <span>{step.title}</span>
                    <small>
                      {
                        {
                          done: "已完成",
                          current: "待办理",
                          pending: "未开始",
                          check: "请核对",
                        }[step.state]
                      }
                    </small>
                  </li>
                ))}
              </ol>
            </details>
          );
        })}
      </div>
    </div>
  );
}

import { useState } from "react";

const DOMAINS = [
  ["policy", "制度政策"],
  ["organization", "组织与党员"],
  ["meeting", "三会一课"],
  ["learning", "学习教育"],
  ["notification", "通知提醒"],
];

/**
 * 领域助手标签：说明本次回答由哪个模块办理，并允许用户切换方向。
 * 领域只影响工具和知识检索范围，不改变确认与审计。
 */
export function AssistantDomainLabel({ assistant, question, onSwitch }) {
  const [open, setOpen] = useState(false);
  if (!assistant?.label) return null;
  return (
    <div className="assistant-domain">
      <span>
        本次由「{assistant.label}」助手办理
        {assistant.selected ? "（你选择的）" : ""}
      </span>
      {question && (
        <button type="button" className="text-button link" onClick={() => setOpen((v) => !v)}>
          切换方向
        </button>
      )}
      {open && (
        <div className="assistant-domain-options">
          {DOMAINS.map(([domain, label]) => (
            <button
              key={domain}
              type="button"
              className={assistant.domain === domain ? "active" : ""}
              onClick={() => {
                setOpen(false);
                onSwitch(domain, label);
              }}
            >
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

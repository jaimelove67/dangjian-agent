import { CheckCircle } from "@phosphor-icons/react";
import { Badge } from "../../components";
import { checklistMaterialType } from "./model";

export function MaterialGapSummary({
  checklist,
  canRegister,
  onOpenChecklist,
  onRegisterItem,
}) {
  if (!checklist) return null;
  const items = (checklist.sections || []).flatMap(
    (section) => section.items || [],
  );
  const missing = items.filter((item) => item.status === "missing");
  const unconfirmed = items.filter((item) => item.status === "unconfirmed");
  const attention = [...missing, ...unconfirmed];
  if (!attention.length) {
    return (
      <div className="material-gap-summary is-clear">
        <CheckCircle size={16} />
        <span>系统核对：当前阶段材料已齐全，暂未发现缺失或待确认项。</span>
        {onOpenChecklist && (
          <button type="button" className="text-button" onClick={onOpenChecklist}>
            查看完整目录
          </button>
        )}
      </div>
    );
  }
  return (
    <section className="material-gap-summary">
      <div className="material-gap-summary-head">
        <div>
          <strong>系统自动核对：当前阶段材料缺口</strong>
          <p>以下结果来自卷内目录，登记材料后会自动更新。</p>
        </div>
        <div className="material-gap-summary-meta">
          <Badge tone="red">缺 {missing.length} 项</Badge>
          <Badge tone="orange">待确认 {unconfirmed.length} 项</Badge>
          {onOpenChecklist && (
            <button
              type="button"
              className="text-button"
              onClick={onOpenChecklist}
            >
              完整目录
            </button>
          )}
        </div>
      </div>
      <div className="material-gap-list">
        {attention.slice(0, 6).map((item) => {
          const materialType = checklistMaterialType(item);
          return (
            <div className="material-gap-item" key={item.code}>
              <Badge tone={item.status === "missing" ? "red" : "orange"}>
                {item.status_label || (item.status === "missing" ? "缺失" : "待确认")}
              </Badge>
              <span>{item.name}</span>
              {canRegister && item.status === "missing" && materialType && (
                <button
                  type="button"
                  className="text-button"
                  onClick={() => onRegisterItem(item)}
                >
                  去登记
                </button>
              )}
            </div>
          );
        })}
      </div>
      {attention.length > 6 && (
        <p className="material-gap-more">
          还有 {attention.length - 6} 项，请查看完整目录。
        </p>
      )}
    </section>
  );
}

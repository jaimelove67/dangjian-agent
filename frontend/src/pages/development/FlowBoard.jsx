import { useState } from "react";
import { CheckCircle, ArrowsClockwise, WarningCircle } from "@phosphor-icons/react";
import { Badge, Loading, ErrorBox } from "../../components";

const REMINDER_LABELS = {
  higher_record: "再上一级党委组织部门备案",
  party_group: "编入党支部和党小组",
  oath: "入党宣誓",
  probationary_expiration: "预备期届满",
  probationary_expiration_advance: "预备期即将届满",
  material_submission: "材料提交",
  material_submission_advance: "材料提交临近",
  training_period: "培养期",
  training_period_advance: "培养期临近",
  meeting_discussion: "会议讨论",
  meeting_discussion_advance: "会议讨论临近",
};
export function FlowBoard({ board, loading, error, canResolve, onSelect, onResolve, onRefresh }) {
  const [backfillFilter, setBackfillFilter] = useState("all");
  const summary = board?.stage_summary || [];
  const visibleStages = summary.filter(
    (stage) =>
      stage.count > 0 ||
      ["applicant", "activist", "candidate", "probationary", "member"].includes(
        stage.stage,
      ),
  );
  return (
    <div className="flow-board-wrap">
      <div className="sub-toolbar">
        <span>
          {board?.notice ||
            "按阶段汇总材料、程序事实和提醒；点击人员进入具体办理。"}
        </span>
        <button
          type="button"
          className="button secondary"
          disabled={loading}
          onClick={onRefresh}
        >
          <ArrowsClockwise size={15} />
          刷新看板
        </button>
      </div>
      {error && <ErrorBox error={error} retry={onRefresh} />}
      {loading && !board && <Loading />}
      {board && (
        <>
          <div className="flow-summary">
            {visibleStages.map((stage) => (
              <span key={stage.stage}>
                {stage.label}
                <strong>{stage.count}</strong>
              </span>
            ))}
          </div>
          <div className="flow-summary">
            <span>补录筛选</span>
            <button
              type="button"
              className={backfillFilter === "all" ? "button primary" : "button secondary"}
              onClick={() => setBackfillFilter("all")}
            >
              全部
            </button>
            <button
              type="button"
              className={
                backfillFilter === "secondary" ? "button primary" : "button secondary"
              }
              onClick={() => setBackfillFilter("secondary")}
            >
              待补二级审议
            </button>
            <button
              type="button"
              className={
                backfillFilter === "publicity" ? "button primary" : "button secondary"
              }
              onClick={() => setBackfillFilter("publicity")}
            >
              待补公示
            </button>
          </div>
          <div className="flow-board">
            {visibleStages.map((stage) => {
              const items = (board.items || []).filter(
                (item) =>
                  item.current_stage === stage.stage &&
                  (backfillFilter === "all" ||
                    (item.missing || []).some((gap) =>
                      backfillFilter === "secondary"
                        ? gap.includes("二级审议")
                        : gap.includes("公示5个工作日"),
                    )),
              );
              if (backfillFilter !== "all" && items.length === 0) return null;
              return (
                <section className="flow-column" key={stage.stage}>
                  <header>
                    <h3>{stage.label}</h3>
                    <Badge
                      tone={
                        ["disqualified", "rejected"].includes(stage.stage)
                          ? "red"
                          : "blue"
                      }
                    >
                      {items.length}
                    </Badge>
                  </header>
                  <div className="flow-column-list">
                    {items.map((item) => (
                      <article className="flow-card" key={item.id}>
                        <button
                          type="button"
                          className="flow-card-title"
                          onClick={() => onSelect(item.id, "材料清单")}
                        >
                          <strong>{item.name}</strong>
                          <span>{item.org_name || "未登记组织"}</span>
                        </button>
                        <div className="flow-card-meta">
                          <span>停留 {item.days_in_stage} 天</span>
                          <span>{item.next_step}</span>
                        </div>
                        {item.missing?.length > 0 && (
                          <div className="flow-gaps">
                            {item.missing.slice(0, 4).map((gap) => (
                              <span key={gap}>
                                <WarningCircle size={12} />
                                {gap}
                              </span>
                            ))}
                            {item.missing.length > 4 && (
                              <span>另有 {item.missing.length - 4} 项</span>
                            )}
                          </div>
                        )}
                        {!item.missing?.length && (
                          <div className="flow-clear">
                            <CheckCircle size={13} />
                            当前阶段未发现登记缺项
                          </div>
                        )}
                        {item.reminders?.length > 0 && (
                          <div className="flow-reminders">
                            {item.reminders.map((reminder) => (
                              <div key={reminder.id}>
                                <span>
                                  {REMINDER_LABELS[reminder.kind] || reminder.kind}
                                  <small>到期 {reminder.due_on}</small>
                                </span>
                                {reminder.kind === "oath" && canResolve ? (
                                  <button
                                    type="button"
                                    className="text-button link"
                                    onClick={() => onResolve(item, reminder)}
                                  >
                                    标记已宣誓
                                  </button>
                                ) : (
                                  <button
                                    type="button"
                                    className="text-button link"
                                    onClick={() =>
                                      onSelect(
                                        item.id,
                                        ["higher_record", "party_group"].includes(
                                          reminder.kind,
                                        )
                                          ? "发展程序"
                                          : "材料清单",
                                      )
                                    }
                                  >
                                    进入办理
                                  </button>
                                )}
                              </div>
                            ))}
                          </div>
                        )}
                      </article>
                    ))}
                    {!items.length && (
                      <div className="flow-empty">本阶段暂无人员</div>
                    )}
                  </div>
                </section>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}

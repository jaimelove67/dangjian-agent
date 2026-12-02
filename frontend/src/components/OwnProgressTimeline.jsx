import { Badge, PanelTitle } from "../components";

const STATUS_TONE = {
  archived: "green",
  missing: "red",
  unconfirmed: "amber",
  optional: "",
};

const NODE_GLYPH = { done: "✓", current: "●", pending: "○" };

function materialTone(status) {
  return STATUS_TONE[status] ?? "";
}

export function OwnProgressTimeline({ progress }) {
  if (!progress) return null;
  const stages = progress.stages || [];
  const materials = progress.materials || [];
  const next = progress.next_stage;
  const personMaterials = materials.filter((item) => item.provider === "self");
  const organizationMaterials = materials.filter(
    (item) => item.provider !== "self",
  );
  return (
    <section className="own-progress">
      <PanelTitle title="我的发展进度" />
      <div className="own-progress-summary">
        <div>
          <span>当前阶段</span>
          <strong>{progress.current_stage_label}</strong>
        </div>
        <div>
          <span>本阶段已停留</span>
          <strong>{progress.days_in_stage} 天</strong>
        </div>
        <div>
          <span>卷内材料</span>
          <strong>
            {progress.archived_count}/{progress.total_count} 项已归档
          </strong>
        </div>
      </div>

      <ol className="own-timeline">
        {stages.map((node) => (
          <li key={node.stage} className={`own-timeline-node is-${node.status}`}>
            <span className="own-timeline-dot" aria-hidden="true">
              {NODE_GLYPH[node.status]}
            </span>
            <div className="own-timeline-body">
              <div className="own-timeline-head">
                <strong>{node.label}</strong>
                <span className="own-timeline-date">
                  {node.entered_on
                    ? `进入 ${node.entered_on}`
                    : node.status === "pending"
                      ? "尚未到达"
                      : "登记日期待补"}
                </span>
                {node.days_in_stage != null && (
                  <span className="own-timeline-days">
                    已停留 {node.days_in_stage} 天
                  </span>
                )}
              </div>
            </div>
          </li>
        ))}
      </ol>

      {next ? (
        <div className="own-next-stage">
          <div className="own-next-head">
            <strong>下一步：{next.target_label}</strong>
            <Badge tone={next.days_remaining > 0 ? "amber" : "green"}>
              {next.days_remaining > 0
                ? `还需 ${next.days_remaining} 天`
                : next.earliest_on
                  ? "时限已满足"
                  : next.min_period_label}
            </Badge>
          </div>
          <p className="own-next-message">{next.message}</p>
          <div className="own-next-facts">
            <span>时限要求：{next.min_period_label}</span>
            {next.earliest_on && <span>最早可办理：{next.earliest_on}</span>}
            {next.required_materials.length > 0 && (
              <span>下一阶段需材料 {next.required_materials.length} 项</span>
            )}
          </div>
        </div>
      ) : (
        <div className="inline-note">
          当前档案未处于常规发展链的下一环节，进度以组织处理结果为准。
        </div>
      )}

      <PanelTitle title="由我撰写或提交的材料" />
      {personMaterials.length ? (
        <div className="table-scroll">
          <table className="own-material-table">
            <thead>
              <tr>
                <th>材料</th>
                <th>所属阶段</th>
                <th>落款日期</th>
                <th>归档状态</th>
              </tr>
            </thead>
            <tbody>
              {personMaterials.map((item) => (
                <tr key={item.code}>
                  <td>
                    <strong>{item.name}</strong>
                    {!item.required && <span className="muted"> · 按需</span>}
                  </td>
                  <td>{item.section_label}</td>
                  <td>{item.document_date || "—"}</td>
                  <td>
                    <Badge tone={materialTone(item.status)}>
                      {item.status_label}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="inline-note">当前阶段暂无需要本人撰写或提交的材料。</div>
      )}

      <PanelTitle title="由支部登记形成的材料" />
      {organizationMaterials.length ? (
        <div className="table-scroll">
          <table className="own-material-table">
            <thead>
              <tr>
                <th>材料</th>
                <th>所属阶段</th>
                <th>落款日期</th>
                <th>归档状态</th>
              </tr>
            </thead>
            <tbody>
              {organizationMaterials.map((item) => (
                <tr key={item.code}>
                  <td>
                    <strong>{item.name}</strong>
                  </td>
                  <td>{item.section_label}</td>
                  <td>{item.document_date || "—"}</td>
                  <td>
                    <Badge tone={materialTone(item.status)}>
                      {item.status_label}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="inline-note">当前阶段暂无需要支部登记的材料。</div>
      )}

      <p className="inline-note own-progress-notice">{progress.notice}</p>
    </section>
  );
}

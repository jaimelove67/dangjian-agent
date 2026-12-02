import { useMemo, useState } from "react";
import {
  ArrowRight,
  CalendarBlank,
  CaretRight,
  Files,
  Info,
  WarningCircle,
} from "@phosphor-icons/react";
import { Badge } from "../../components";
import { buildTimeline } from "../../development-timeline";

const MATERIAL_TONE = {
  ok: "green",
  archived: "green",
  pending: "orange",
  unconfirmed: "orange",
  missing: "red",
  optional: "gray",
  not_applicable: "gray",
};

const MATERIAL_DOT = {
  ok: "ok",
  archived: "ok",
  pending: "wait",
  unconfirmed: "wait",
  missing: "miss",
  optional: "skip",
  not_applicable: "skip",
};

const SECTION_SHORT = {
  application: "申请入党",
  activist: "积极分子",
  candidate: "发展对象",
  reception: "预备接收",
  probationary: "转正考察",
};

function stateOf(node) {
  if (node.status === "done" && node.byStage) {
    return { label: "阶段已完成", tone: "done-light" };
  }
  return (
    {
      done: { label: "已完成", tone: "done" },
      current: { label: "进行中", tone: "current" },
      missing: { label: "待登记", tone: "missing" },
      pending: { label: "未开始", tone: "pending" },
    }[node.status] || { label: "未开始", tone: "pending" }
  );
}

function groupNodes(nodes) {
  const sections = [];
  for (const node of nodes) {
    // 带 group 的节点开启新分区；groupOnly 节点只作为分区标题，本身不出卡片。
    if (node.group) {
      sections.push({
        key: node.no,
        title: node.group.title,
        no: node.group.no,
        nodes: [],
      });
      if (node.status === "group") continue;
    }
    if (!sections.length) {
      sections.push({ key: "lead", title: "申请入党", no: "1", nodes: [] });
    }
    sections[sections.length - 1].nodes.push(node);
  }
  return sections;
}

export function DevelopmentTimeline({ detail, stage, checklist, onOpenMaterials }) {
  const stageLabel = stage || "";
  const nodes = useMemo(() => {
    const procedures = detail?.procedures || {};
    return buildTimeline({ stage: stageLabel, procedures, checklist });
  }, [stageLabel, detail?.procedures, checklist]);
  const sections = useMemo(() => groupNodes(nodes), [nodes]);
  const currentNo = nodes.find((node) => node.isCurrent)?.no || "";
  const [selectedNo, setSelectedNo] = useState("");
  const activeNo = selectedNo || currentNo || nodes.find((n) => !n.groupOnly)?.no || "";
  const active = nodes.find((node) => node.no === activeNo);

  const leafNodes = nodes.filter((node) => !node.groupOnly);
  const doneCount = leafNodes.filter((node) => node.status === "done").length;
  const todoCount = leafNodes.filter((node) => node.status === "missing").length;
  const materialTotal = leafNodes.reduce((sum, node) => sum + node.materials.length, 0);
  const materialArchived = leafNodes.reduce(
    (sum, node) =>
      sum +
      node.materials.filter((item) => ["ok", "archived"].includes(item.status)).length,
    0,
  );
  const activeArchived = active?.materials.filter((item) =>
    ["ok", "archived"].includes(item.status),
  ).length;

  return (
    <div className="dev-timeline">
      <div className="dev-summary">
        <div className="dev-summary-item">
          <span>节点完成</span>
          <strong>
            {doneCount}
            <em>/ {leafNodes.length}</em>
          </strong>
        </div>
        <div className="dev-summary-item">
          <span>待补登记</span>
          <strong className={todoCount ? "warn" : ""}>{todoCount}</strong>
        </div>
        <div className="dev-summary-item">
          <span>卷内材料</span>
          <strong>
            {materialArchived}
            <em>/ {materialTotal}</em>
          </strong>
        </div>
        <div className="dev-summary-note">
          <Info size={15} />
          <span>
            节点状态取自已登记程序记录与当前阶段；未登记标"待登记"，不按材料推断结论。
          </span>
        </div>
      </div>

      <div className="dev-timeline-body">
        <div className="dev-flow">
          {sections.map((section) => (
            <section className="dev-flow-section" key={section.key}>
              <header className="dev-flow-head">
                <span className="dev-flow-head-no">{section.no}</span>
                <h4>{section.title}</h4>
                <span className="dev-flow-head-count">{section.nodes.length} 步</span>
              </header>
              <div className="dev-flow-body">
                {section.nodes.map((node) => {
                  const state = stateOf(node);
                  const archived = node.materials.filter((item) =>
                    ["ok", "archived"].includes(item.status),
                  ).length;
                  return (
                    <button
                      type="button"
                      key={node.no}
                      className={`dev-node ${state.tone}${
                        node.isCurrent ? " here" : ""
                      }${node.no === activeNo ? " active" : ""}`}
                      onClick={() => setSelectedNo(node.no)}
                    >
                      <span className={`dev-node-no ${state.tone}`}>{node.no}</span>
                      <span className="dev-node-main">
                        <span className="dev-node-title">
                          {node.title}
                          <em className={`dev-node-state ${state.tone}`}>
                            {state.label}
                          </em>
                        </span>
                        <span className="dev-node-meta">
                          <span>
                            <CalendarBlank size={13} />
                            {node.date || (node.baseline ? "档案起点" : "未登记日期")}
                          </span>
                          <span>
                            <Files size={13} />
                            {node.materials.length
                              ? `材料 ${archived}/${node.materials.length}`
                              : "无卷内材料"}
                          </span>
                        </span>
                      </span>
                      <CaretRight size={14} className="dev-node-arrow" />
                    </button>
                  );
                })}
              </div>
            </section>
          ))}
        </div>

        <aside className="dev-side">
          {active ? (
            <>
              <header className="dev-side-head">
                <span className="dev-side-no">{active.no}</span>
                <div>
                  <h3>{active.title}</h3>
                  <p>{active.detail}</p>
                </div>
              </header>

              {active.materials.length ? (
                <>
                  <div className="dev-side-bar-wrap">
                    <span>
                      材料 {activeArchived}/{active.materials.length} 已归档
                    </span>
                    <div className="dev-side-bar">
                      <i
                        style={{
                          width: `${Math.round(
                            (activeArchived / active.materials.length) * 100,
                          )}%`,
                        }}
                      />
                    </div>
                  </div>
                  <ul className="dev-materials">
                    {active.materials.map((item) => (
                      <li key={item.code} className={MATERIAL_DOT[item.status] || "skip"}>
                        <span className="dev-material-dot" />
                        <span className="dev-material-idx">{item.no}</span>
                        <span className="dev-material-name">
                          {item.name}
                          {item.note && <small>{item.note}</small>}
                        </span>
                        <Badge tone={MATERIAL_TONE[item.status] || "blue"}>
                          {item.statusLabel}
                        </Badge>
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <div className="dev-side-empty">
                  <Files size={22} />
                  <span>
                    该节点以程序记录、会议和审议事实为准，卷内目录未单列材料。
                  </span>
                </div>
              )}

              {!checklist && (
                <div className="dev-side-warn">
                  <WarningCircle size={14} />
                  尚未取到卷内目录核对结果，材料状态暂无法显示。
                </div>
              )}

              {checklist?.sections?.length ? (
                <div className="dev-overview">
                  <span className="dev-overview-title">全档卷内目录</span>
                  {checklist.sections.map((section) => {
                    const pct = section.total
                      ? Math.round((section.archived / section.total) * 100)
                      : 0;
                    return (
                      <div className="dev-overview-row" key={section.key}>
                        <span className="dev-overview-label">
                          {SECTION_SHORT[section.key] ||
                            section.label.replace(/^[一二三四五]、/, "")}
                        </span>
                        <div className="dev-overview-bar">
                          <i style={{ width: `${pct}%` }} />
                        </div>
                        <em>
                          {section.archived}/{section.total}
                        </em>
                      </div>
                    );
                  })}
                </div>
              ) : null}

              {onOpenMaterials && (
                <button
                  type="button"
                  className="dev-side-link"
                  onClick={onOpenMaterials}
                >
                  去材料清单登记
                  <ArrowRight size={14} />
                </button>
              )}
            </>
          ) : (
            <div className="dev-side-empty">选择一个节点查看对应材料</div>
          )}
        </aside>
      </div>
    </div>
  );
}

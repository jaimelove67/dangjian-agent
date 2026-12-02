import { Badge, Empty } from "../../components";

export function ArchiveChecklistPanel({ checklist, materials, onOpenMaterials, onDownload }) {
  if (!checklist) {
    return (
      <Empty
        title="暂无卷内目录核对结果"
        description="当前档案尚未返回 38 项材料核对结果，请刷新后重试或核对人员档案。"
      />
    );
  }
  const materialById = new Map(materials.map((item) => [String(item.id), item]));
  const tone = (status) =>
    ({
      ok: "green",
      pending: "orange",
      not_applicable: "gray",
      archived: "green",
      missing: "red",
      unconfirmed: "orange",
      optional: "gray",
    })[status] || "blue";
  return (
    <div className="archive-checklist">
      <div className="inline-note">
        <strong>{checklist.label}</strong>：{checklist.message}
        <span>
          共 {checklist.total} 项，已归档 {checklist.archived} 项，缺材料 {checklist.missing} 项，待人工确认 {checklist.unconfirmed} 项。
        </span>
      </div>
      {checklist.sections.map((section) => (
        <section className="archive-checklist-section" key={section.key}>
          <div className="sub-toolbar">
            <strong>{section.label}</strong>
            <span>
              已归档 {section.archived} / {section.total}，缺材料 {section.missing}，待确认 {section.unconfirmed}
            </span>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>编号</th>
                  <th>材料名称</th>
                  <th>载体</th>
                  <th>核对状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {section.items.map((item) => {
                  const material = materialById.get(String(item.material_id || ""));
                  return (
                    <tr key={item.code}>
                      <td>{item.no}</td>
                      <td>
                        <strong>{item.name}</strong>
                        <small className="cell-subtext">
                          {item.note || "具体材料要求以组织审核为准"}
                        </small>
                      </td>
                      <td>{item.carrier_label || "—"}</td>
                      <td>
                        <Badge tone={tone(item.status)}>{item.status_label || item.status}</Badge>
                      </td>
                      <td>
                        {material && material.has_file ? (
                          <button
                            type="button"
                            className="text-button link"
                            onClick={() => onDownload(material)}
                          >
                            下载原件
                          </button>
                        ) : item.status === "missing" || item.status === "unconfirmed" ? (
                          <button
                            type="button"
                            className="text-button link"
                            onClick={onOpenMaterials}
                          >
                            去材料清单
                          </button>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      ))}
      <p className="page-note">
        卷内目录依据学校发展党员综合资料整理，只提示缺项和待确认项，不替代组织核验，也不阻断阶段流转。
      </p>
    </div>
  );
}

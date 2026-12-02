import { useEffect, useMemo, useState } from "react";
import { CaretDown, DownloadSimple, Plus, Trash } from "@phosphor-icons/react";
import { backend } from "../../api";
import { Badge, Field, Modal } from "../../components";

/**
 * 学校《培养考察登记表》栏目映射。
 *
 * 口径：这里只维护"哪几项材料支撑哪一个栏目"，不生成表内容、不代替组织填写。
 * 支部可看可导（照着填表），只有学校管理员能改（表结构是学校统一口径）。
 */

const EDIT_ROLES = ["school_admin", "system_admin"];

function emptyColumn(index) {
  return { id: `c${index + 1}`, label: "", codes: [], note: "" };
}

function coverageOf(columns) {
  const mapped = new Set();
  columns.forEach((column) => (column.codes || []).forEach((code) => mapped.add(code)));
  return mapped.size;
}

export function FormMappingDialog({ session, onClose }) {
  const [data, setData] = useState(null);
  const [form, setForm] = useState({ form_name: "", form_issuer: "", note: "", columns: [] });
  const [editing, setEditing] = useState(false);
  const [openColumn, setOpenColumn] = useState(-1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const canEdit = EDIT_ROLES.includes(session.user.role);

  useEffect(() => {
    let alive = true;
    backend
      .formMapping()
      .then((payload) => {
        if (!alive) return;
        setData(payload);
        setForm({
          form_name: payload.form_name || "",
          form_issuer: payload.form_issuer || "",
          note: payload.note || "",
          columns: payload.columns || [],
        });
      })
      .catch((err) => alive && setError(err.message || "加载失败"));
    return () => {
      alive = false;
    };
  }, []);

  const sections = useMemo(() => {
    if (!data) return [];
    const groups = new Map();
    data.items.forEach((item) => {
      if (!groups.has(item.section)) {
        groups.set(item.section, { key: item.section, label: item.section_label, items: [] });
      }
      groups.get(item.section).items.push(item);
    });
    return [...groups.values()];
  }, [data]);

  const itemByCode = useMemo(() => {
    const index = new Map();
    (data?.items || []).forEach((item) => index.set(item.code, item));
    return index;
  }, [data]);

  const mappedCount = editing ? coverageOf(form.columns) : data?.coverage?.mapped || 0;
  const unmapped = useMemo(
    () => (data?.items || []).filter((item) => item.column_labels.length === 0),
    [data],
  );

  const patchColumn = (index, patch) => {
    setForm((prev) => ({
      ...prev,
      columns: prev.columns.map((column, i) => (i === index ? { ...column, ...patch } : column)),
    }));
  };

  const toggleCode = (index, code) => {
    const column = form.columns[index];
    const codes = column.codes.includes(code)
      ? column.codes.filter((item) => item !== code)
      : [...column.codes, code];
    patchColumn(index, { codes });
  };

  const save = async () => {
    setBusy(true);
    setError("");
    try {
      const payload = await backend.saveFormMapping({
        form_name: form.form_name,
        form_issuer: form.form_issuer,
        note: form.note,
        columns: form.columns.map((column, i) => ({
          id: column.id || `c${i + 1}`,
          label: column.label,
          codes: column.codes,
          note: column.note || "",
        })),
        expected_revision: data?.revision || 0,
      });
      setData(payload);
      setForm({
        form_name: payload.form_name || "",
        form_issuer: payload.form_issuer || "",
        note: payload.note || "",
        columns: payload.columns || [],
      });
      setEditing(false);
      setOpenColumn(-1);
    } catch (err) {
      setError(err.message || "保存失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="培养考察登记表对照" onClose={onClose} wide>
      {!data && !error && <p className="muted">加载中…</p>}
      {error && <div className="form-error">{error}</div>}
      {data && (
        <div className="form-mapping">
          <div className="inline-note">
            {"这里只标注「哪几项材料支撑登记表的哪一栏」，系统不代填表格内容。覆盖率按 38 项目录项去重计算。"}
          </div>

          {!editing && (
            <>
              <div className="form-mapping-head">
                <div>
                  <strong>{data.form_name || "尚未配置表格名称"}</strong>
                  <small className="cell-subtext">
                    {data.form_issuer || "发文单位/文号待补"}
                    {data.note ? ` · ${data.note}` : ""}
                  </small>
                </div>
                <div className="form-mapping-actions">
                  <Badge tone={mappedCount === 38 ? "green" : mappedCount ? "orange" : "gray"}>
                    {`已映射 ${mappedCount} / 38`}
                  </Badge>
                  <button className="button secondary" onClick={() => backend.formMappingExport()}>
                    <DownloadSimple size={16} />
                    导出对照表
                  </button>
                  {canEdit && (
                    <button
                      className="button"
                      onClick={() => {
                        setEditing(true);
                        setError("");
                      }}
                    >
                      维护映射
                    </button>
                  )}
                </div>
              </div>

              {data.columns.length === 0 ? (
                <div className="form-mapping-empty">
                  <p>
                    <strong>还没有配置栏目。</strong>
                    请让学校管理员把登记表的栏目名照抄进来，再把对应的材料勾上；配置之前，
                    支部仍可按 38 项目录准备材料。
                  </p>
                </div>
              ) : (
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th style={{ width: "34%" }}>栏目名称</th>
                        <th>支撑材料</th>
                        <th style={{ width: "26%" }}>说明</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.columns.map((column) => (
                        <tr key={column.id}>
                          <td>
                            <strong>{column.label}</strong>
                          </td>
                          <td>
                            {column.codes.length === 0 ? (
                              <span className="muted">未挂材料</span>
                            ) : (
                              <span>
                                {column.codes
                                  .map((code) => {
                                    const item = itemByCode.get(code);
                                    return item ? `${item.no}. ${item.name}` : code;
                                  })
                                  .join("；")}
                              </span>
                            )}
                          </td>
                          <td>{column.note || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {unmapped.length > 0 && (
                <p className="form-mapping-unmapped">
                  <strong>{`还有 ${unmapped.length} 项材料未对应栏目：`}</strong>
                  {unmapped
                    .slice(0, 6)
                    .map((item) => `${item.no}. ${item.name}`)
                    .join("；")}
                  {unmapped.length > 6 ? ` 等 ${unmapped.length} 项，完整清单一律见导出的对照表。` : ""}
                </p>
              )}
            </>
          )}

          {editing && (
            <>
              <div className="form-mapping-grid">
                <Field label="表格名称">
                  <input
                    value={form.form_name}
                    maxLength={200}
                    placeholder="照抄表头，例如：入党积极分子、发展对象培养考察登记表"
                    onChange={(event) => setForm({ ...form, form_name: event.target.value })}
                  />
                </Field>
                <Field label="发文单位/文号">
                  <input
                    value={form.form_issuer}
                    maxLength={200}
                    placeholder="例如：湘大组〔2025〕3 号"
                    onChange={(event) => setForm({ ...form, form_issuer: event.target.value })}
                  />
                </Field>
                <Field label="使用说明">
                  <input
                    value={form.note}
                    maxLength={500}
                    placeholder="例如：按季度填写，培养联系人签名"
                    onChange={(event) => setForm({ ...form, note: event.target.value })}
                  />
                </Field>
              </div>

              <div className="form-mapping-editor-head">
                <strong>{`栏目（${form.columns.length} 栏，已映射 ${mappedCount} / 38 项）`}</strong>
                <button
                  className="button secondary"
                  onClick={() => {
                    setForm((prev) => ({
                      ...prev,
                      columns: [...prev.columns, emptyColumn(prev.columns.length)],
                    }));
                    setOpenColumn(form.columns.length);
                  }}
                >
                  <Plus size={16} />
                  新增栏目
                </button>
              </div>

              {form.columns.length === 0 && (
                <p className="muted">
                  先按登记表表头一栏一栏加进来；栏目名可以暂时不挂材料，保存后覆盖率会提示还有哪些项没对应。
                </p>
              )}

              <div className="form-mapping-columns">
                {form.columns.map((column, index) => (
                  <div className="form-mapping-column" key={column.id || index}>
                    <div className="form-mapping-column-row">
                      <input
                        className="form-mapping-label"
                        value={column.label}
                        maxLength={100}
                        placeholder="栏目名称（照抄表头）"
                        onChange={(event) => patchColumn(index, { label: event.target.value })}
                      />
                      <button
                        className="text-button link"
                        onClick={() => setOpenColumn(openColumn === index ? -1 : index)}
                      >
                        <CaretDown size={14} />
                        {`支撑材料 ${column.codes.length}`}
                      </button>
                      <input
                        className="form-mapping-note"
                        value={column.note || ""}
                        maxLength={500}
                        placeholder="标注（选填）"
                        onChange={(event) => patchColumn(index, { note: event.target.value })}
                      />
                      <button
                        className="text-button danger"
                        title="删除该栏目"
                        onClick={() => {
                          setForm((prev) => ({
                            ...prev,
                            columns: prev.columns.filter((_, i) => i !== index),
                          }));
                          setOpenColumn(-1);
                        }}
                      >
                        <Trash size={15} />
                      </button>
                    </div>
                    {openColumn === index && (
                      <div className="form-mapping-picker">
                        {sections.map((section) => (
                          <div className="form-mapping-section" key={section.key}>
                            <strong>{section.label}</strong>
                            <div className="form-mapping-checks">
                              {section.items.map((item) => (
                                <label className="form-mapping-check" key={item.code}>
                                  <input
                                    type="checkbox"
                                    checked={column.codes.includes(item.code)}
                                    onChange={() => toggleCode(index, item.code)}
                                  />
                                  <span>{`${item.no}. ${item.name}`}</span>
                                </label>
                              ))}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>

              {error && <div className="form-error">{error}</div>}
              <div className="modal-actions">
                <button
                  className="button secondary"
                  onClick={() => {
                    setEditing(false);
                    setError("");
                    setOpenColumn(-1);
                    setForm({
                      form_name: data.form_name || "",
                      form_issuer: data.form_issuer || "",
                      note: data.note || "",
                      columns: data.columns || [],
                    });
                  }}
                >
                  取消
                </button>
                <button className="button primary" onClick={save} disabled={busy}>
                  {busy ? "保存中…" : "保存映射"}
                </button>
              </div>
            </>
          )}
        </div>
      )}
    </Modal>
  );
}

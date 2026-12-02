import { useEffect, useState } from "react";
import { FileText, DownloadSimple, ArrowsClockwise, WarningCircle } from "@phosphor-icons/react";
import { useApp } from "../app-context";
import { useStore } from "../store";
import { IS_LIVE, getSession } from "../api";
import { formatBusinessTime } from "../business-time";
import { roleApi } from "../role-api";
import { useManagedWorkspace } from "../role-hooks";
import { hasPermission } from "../roles";
import { MATERIAL_CATEGORIES } from "../role-data";
import { getDemoFile } from "../demo-files";
import {
  PageHeader,
  SearchInput,
  Select,
  Badge,
  Empty,
  Loading,
  ErrorBox,
  Modal,
  Field,
  Pagination,
  downloadBlob,
} from "../components";

function previewKind(blob, fileName = "") {
  const mime = String(blob?.type || "").split(";")[0].toLowerCase();
  const extension = fileName.toLowerCase().split(".").pop();
  if (mime === "application/pdf" || extension === "pdf") return "pdf";
  if (
    mime.startsWith("image/") ||
    ["png", "jpg", "jpeg", "gif", "webp"].includes(extension)
  )
    return "image";
  if (
    mime.startsWith("text/") ||
    ["txt", "md", "csv", "json"].includes(extension)
  )
    return "text";
  return "unsupported";
}

export function MaterialInbox() {
  const { session, routeParams } = useApp();
  const { data, update, notify } = useStore();
  const w = useManagedWorkspace();
  const [selected, setSelected] = useState(routeParams.profileId || "");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState([]);
  const [loadedKey, setLoadedKey] = useState("");
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState(null);
  const [preview, setPreview] = useState({ status: "idle" });
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);
  const [receiptBusy, setReceiptBusy] = useState(false);
  const [reviewing, setReviewing] = useState(null);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewError, setReviewError] = useState(null);
  const [reviewHistory, setReviewHistory] = useState(null);
  const [reviewLoading, setReviewLoading] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  useEffect(() => {
    if (!selected && w.members.length) setSelected(w.members[0].id);
  }, [w.members.length, selected]);
  useEffect(() => {
    if (!IS_LIVE || !selected) return;
    let active = true;
    setItems([]);
    setTotal(0);
    setDetail(null);
    setLoadedKey("");
    setLoading(true);
    setError(null);
    roleApi
      .receivedMaterials(selected, page)
      .then((res) => {
        if (active) {
          setItems(
            (res.items || []).map((m) => ({
              ...m,
              profile_id: m.profile_id || selected,
            })),
          );
          setTotal(res.total || 0);
          setLoadedKey(`${selected}:${page}`);
        }
      })
      .catch((e) => {
        if (active) setError(e);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selected, page, session.user.id, reloadKey]);
  useEffect(() => {
    let active = true;
    let objectUrl = "";
    if (!detail) {
      setPreview({ status: "idle" });
      return () => {};
    }
    if (detail.has_file === false) {
      setPreview({ status: "missing" });
      return () => {};
    }
    const profile = detail.profile_id || selected;
    if (!profile || !detail.id) {
      setPreview({ status: "error", message: "材料缺少关联档案或文件编号。" });
      return () => {};
    }
    setPreview({ status: "loading" });
    const loader = IS_LIVE
      ? roleApi.receivedFile(profile, detail.id)
      : getDemoFile(detail.id, detail.owner_id);
    loader
      .then(async (blob) => {
        if (!active) return;
        const kind = previewKind(blob, detail.file_name || detail.title || "");
        if (kind === "text") {
          const text = await blob.text();
          if (active) setPreview({ status: "ready", kind, text });
          return;
        }
        if (kind === "pdf" || kind === "image") {
          objectUrl = URL.createObjectURL(blob);
          setPreview({ status: "ready", kind, url: objectUrl });
          return;
        }
        setPreview({ status: "unsupported", kind });
      })
      .catch((failure) => {
        if (active)
          setPreview({
            status: "error",
            message: failure?.message || "文件读取失败，请下载原件查看。",
          });
      });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [detail, selected, session.user.id]);
  useEffect(() => {
    let active = true;
    if (!detail) {
      setReviewHistory(null);
      setReviewLoading(false);
      return () => {};
    }
    const profile = detail.profile_id || selected;
    if (!profile) {
      setReviewHistory(null);
      return () => {};
    }
    if (!IS_LIVE) {
      const reviews = (data.materialReviews || []).filter(
        (review) => review.material_id === detail.id,
      );
      const prior = detail.previous_material_id
        ? data.personalMaterials.find(
            (material) => material.id === detail.previous_material_id,
          )
        : null;
      setReviewHistory({
        reviews,
        previous_material: prior
          ? {
              ...prior,
              reviews: (data.materialReviews || []).filter(
                (review) => review.material_id === prior.id,
              ),
            }
          : null,
      });
      return () => {};
    }
    setReviewLoading(true);
    setReviewHistory(null);
    roleApi
      .receivedMaterialReviews(profile, detail.id)
      .then((value) => {
        if (!active) return;
        setReviewHistory(value);
        if (value?.material) {
          setDetail((prev) =>
            prev && prev.id === value.material.id
              ? { ...prev, ...value.material }
              : prev,
          );
          setItems((prev) =>
            prev.map((item) =>
              item.id === value.material.id
                ? { ...item, ...value.material }
                : item,
            ),
          );
        }
      })
      .catch(() => {
        if (active)
          setReviewHistory({
            reviews: [],
            previous_material: null,
            error: "暂时无法读取审核记录，请刷新后重试。",
          });
      })
      .finally(() => {
        if (active) setReviewLoading(false);
      });
    return () => {
      active = false;
    };
  }, [detail?.id, selected, session.user.id]);
  const ids = new Set(w.members.map((m) => m.id));
  const all = IS_LIVE
    ? loadedKey === `${selected}:${page}`
      ? items
      : []
    : data.personalMaterials.filter((m) => ids.has(m.profile_id));
  const filtered = all.filter(
    (m) =>
      (!IS_LIVE || m.profile_id === undefined || m.profile_id === selected) &&
      (!query ||
        `${m.title} ${w.members.find((p) => p.id === m.profile_id)?.name || ""}`.includes(
          query,
        )),
  );
  function view(m) {
    setError(null);
    setDetail(m);
  }
  function viewedAtFor(m) {
    if (IS_LIVE) return m.my_viewed_at || "";
    return (
      data.materialReceipts.find(
        (r) => r.material_id === m.id && r.viewer_id === session.user.id,
      )?.viewed_at || ""
    );
  }
  function reviewStatusMeta(m) {
    if (m.review_status === "approved")
      return { label: "已通过", tone: "green" };
    if (m.review_status === "returned")
      return { label: "已退回", tone: "red" };
    return { label: "待审核", tone: "orange" };
  }
  const canReviewSelected =
    hasPermission(session, "member.material_review") &&
    detail?.has_file !== false &&
    detail?.review_status !== "approved" &&
    detail?.review_status !== "returned" &&
    !(
      session.user.profile_id &&
      (detail?.profile_id || selected) === session.user.profile_id
    );
  async function completeReview() {
    if (!detail) return;
    setError(null);
    if (!IS_LIVE) {
      if (
        !data.materialReceipts.some(
          (r) =>
            r.material_id === detail.id && r.viewer_id === session.user.id,
        )
      )
        update("materialReceipts", (prev) => [
          ...prev,
          {
            material_id: detail.id,
            viewer_id: session.user.id,
            viewed_at: new Date().toISOString(),
          },
        ]);
      notify("材料查阅时间已记录");
      setDetail(null);
      return;
    }
    setReceiptBusy(true);
    try {
      const result = await roleApi.receiptMaterial(
        detail.profile_id || selected,
        detail.id,
      );
      setItems((prev) =>
        prev.map((item) =>
          item.id === detail.id
            ? {
                ...item,
                my_viewed_at: result.viewed_at,
                last_viewed_at: result.viewed_at,
              }
            : item,
        ),
      );
      notify("材料查阅时间已记录");
      setDetail(null);
    } catch (e) {
      notify(e.message, "error");
    } finally {
      setReceiptBusy(false);
    }
  }
  async function submitReview(e) {
    e.preventDefault();
    if (!reviewing?.material) return;
    const opinion = String(
      new FormData(e.currentTarget).get("opinion") || "",
    ).trim();
    if (reviewing.decision === "returned" && !opinion) {
      setReviewError(new Error("退回时必须填写退回原因。"));
      return;
    }
    setReviewBusy(true);
    setReviewError(null);
    try {
      const material = reviewing.material;
      if (IS_LIVE) {
        const result = await roleApi.reviewPersonalMaterial(
          material.profile_id || selected,
          material.id,
          { decision: reviewing.decision, opinion },
        );
        setItems((prev) =>
          prev.map((item) =>
            item.id === material.id ? { ...item, ...result.material } : item,
          ),
        );
        setDetail((prev) =>
          prev && prev.id === material.id
            ? { ...prev, ...result.material }
            : prev,
        );
        setReviewHistory(result);
      } else {
        const now = new Date().toISOString();
        const record = {
          id: crypto.randomUUID(),
          material_id: material.id,
          decision: reviewing.decision,
          opinion,
          reviewer_name: session.user.name,
          created_at: now,
        };
        const patch = {
          review_status: reviewing.decision,
          review_note: opinion,
          reviewed_at: now,
          reviewer_name: session.user.name,
        };
        update("personalMaterials", (prev) =>
          prev.map((item) =>
            item.id === material.id ? { ...item, ...patch } : item,
          ),
        );
        update("materialReviews", (prev) => [record, ...prev]);
        setItems((prev) =>
          prev.map((item) =>
            item.id === material.id ? { ...item, ...patch } : item,
          ),
        );
        setDetail((prev) =>
          prev && prev.id === material.id ? { ...prev, ...patch } : prev,
        );
        setReviewHistory((prev) => ({
          ...(prev || {}),
          reviews: [record, ...(prev?.reviews || [])],
        }));
      }
      notify(
        reviewing.decision === "approved"
          ? "材料审核已通过"
          : "材料已退回，本人可修改重交",
      );
      setReviewing(null);
    } catch (failure) {
      setReviewError(failure);
    } finally {
      setReviewBusy(false);
    }
  }
  async function download(m) {
    try {
      if (!hasPermission(session, "member.query"))
        throw new Error("当前账号没有接收材料的权限。");
      const profile = m.profile_id;
      if (
        IS_LIVE &&
        (profile !== selected || loadedKey !== `${selected}:${page}`)
      )
        throw new Error("材料列表已变化，请重新选择后下载。");
      if (!w.members.some((p) => p.id === profile))
        throw new Error("该材料不在当前组织范围。");
      const blob = IS_LIVE
        ? await roleApi.receivedFile(profile, m.id)
        : await getDemoFile(m.id, m.owner_id);
      if (getSession()?.user?.id === session.user.id)
        downloadBlob(blob, m.file_name);
    } catch (e) {
      notify(e.message, "error");
    }
  }
  return (
    <section className="panel workspace-panel">
      <PageHeader
        title="材料接收"
        subtitle="按授权组织接收个人材料，核对原件与提交说明"
      />
      <div className="table-toolbar">
        <SearchInput
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="搜索材料标题或提交人"
        />
        {IS_LIVE && (
          <Select
            label="选择提交人"
            value={selected}
            onChange={(e) => {
              setSelected(e.target.value);
              setPage(1);
            }}
          >
            {w.members.map((p) => (
              <option value={p.id} key={p.id}>
                {p.name} · {p.organization}
              </option>
            ))}
          </Select>
        )}
        <span className="toolbar-spacer" />
        <button
          type="button"
          className="button secondary"
          disabled={loading}
          onClick={() => {
            setPage(1);
            setReloadKey((value) => value + 1);
            w.reload();
          }}
        >
          <ArrowsClockwise size={16} />
          刷新
        </button>
        <Badge tone="blue">组织授权接收</Badge>
      </div>
      {(error || w.error) && (
        <ErrorBox error={error || w.error} retry={w.reload} />
      )}
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>材料名称</th>
              <th>提交人</th>
              <th>所属组织</th>
              <th>提交时间</th>
              <th>审核状态</th>
              <th>接收记录</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((m) => (
              <tr key={m.id}>
                <td>
                  <button className="file-name" onClick={() => view(m)}>
                    <FileText size={22} />
                    {m.title}
                  </button>
                  <small className="cell-subtext">
                    {MATERIAL_CATEGORIES[m.category]}
                  </small>
                </td>
                <td>
                  {w.members.find((p) => p.id === (m.profile_id || selected))
                    ?.name || "—"}
                </td>
                <td>
                  {w.members.find((p) => p.id === (m.profile_id || selected))
                    ?.organization || "—"}
                </td>
                <td>{m.created_at.slice(0, 10)}</td>
                <td>
                  <Badge tone={reviewStatusMeta(m).tone}>
                    {reviewStatusMeta(m).label}
                  </Badge>
                  {m.reviewed_at && (
                    <small className="cell-subtext">
                      {formatBusinessTime(m.reviewed_at)}
                    </small>
                  )}
                </td>
                <td>
                  <Badge tone={viewedAtFor(m) ? "green" : "blue"}>
                    {viewedAtFor(m) ? "已查阅" : "已提交"}
                  </Badge>
                  {viewedAtFor(m) && (
                    <small className="cell-subtext">
                      {formatBusinessTime(viewedAtFor(m))}
                    </small>
                  )}
                </td>
                <td>
                  <button className="text-button link" onClick={() => view(m)}>
                    查阅
                  </button>
                  <button
                    className="text-button link separated-action"
                    disabled={!IS_LIVE && !m.has_file}
                    onClick={() => download(m)}
                  >
                    下载原件
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {(loading || w.loading) && <Loading />}
        {!filtered.length && !loading && !w.loading && (
          <Empty
            title="暂无已提交材料"
            description="仅接收已明确关联档案且处于授权组织范围内的个人材料。"
          />
        )}
      </div>
      {IS_LIVE && total > 20 && (
        <div className="table-footer">
          <Pagination
            page={page}
            pages={Math.ceil(total / 20)}
            total={total}
            onChange={setPage}
          />
        </div>
      )}
      <div className="page-note">
        点击“完成查阅”记录当前账号的查阅时间；支部书记可审核通过或退回。查阅和审核均不代表发展材料核验、归档或党员发展决定。
      </div>
      {detail && !reviewing && (
        <Modal title="查阅个人材料" wide flat onClose={() => setDetail(null)}>
          <div className="document-heading">
            <FileText size={35} />
            <div>
              <h3>{detail.title}</h3>
              <p>
                {detail.file_name} · {detail.created_at.slice(0, 10)}
              </p>
            </div>
          </div>
          <p className="body-copy">{detail.description || "无补充说明"}</p>
          <div className="material-review-status">
            <Badge tone={reviewStatusMeta(detail).tone}>
              {reviewStatusMeta(detail).label}
            </Badge>
            {detail.reviewed_at && (
              <small>
                {formatBusinessTime(detail.reviewed_at)}
                {detail.reviewer_name ? ` · ${detail.reviewer_name}` : ""}
              </small>
            )}
          </div>
          {detail.review_status === "returned" && (
            <div className="material-returned-note" role="alert">
              <WarningCircle size={18} />
              <div>
                <strong>材料已退回</strong>
                <p>{detail.review_note || "请按审核意见修改后重新提交。"}</p>
              </div>
            </div>
          )}
          <div className="material-review-records" aria-label="审核记录">
            <div className="material-review-records-title">
              <FileText size={17} />
              <strong>审核记录</strong>
            </div>
            {reviewLoading ? (
              <Loading />
            ) : reviewHistory?.error ? (
              <p className="inline-note">{reviewHistory.error}</p>
            ) : reviewHistory?.reviews?.length ? (
              <ul className="material-review-list">
                {reviewHistory.reviews.map((review) => (
                  <li key={review.id}>
                    <div className="material-review-item-head">
                      <Badge tone={review.decision === "approved" ? "green" : "red"}>
                        {review.decision === "approved" ? "审核通过" : "已退回"}
                      </Badge>
                      <small>
                        {formatBusinessTime(review.created_at)} ·{" "}
                        {review.reviewer_name || "审核人待核对"}
                      </small>
                    </div>
                    <p>{review.opinion || "未填写审核意见"}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="inline-note">尚未审核，等待支部书记办理。</p>
            )}
            {reviewHistory?.previous_material && (
              <div className="material-previous">
                <strong>前次提交：{reviewHistory.previous_material.title}</strong>
                <small>
                  {formatBusinessTime(reviewHistory.previous_material.created_at)} ·{" "}
                  {reviewHistory.previous_material.review_status === "returned"
                    ? "已退回"
                    : reviewHistory.previous_material.review_status === "approved"
                      ? "审核通过"
                      : "已提交"}
                </small>
                {reviewHistory.previous_material.reviews?.length ? (
                  <ul className="material-review-list">
                    {reviewHistory.previous_material.reviews.map((review) => (
                      <li key={review.id}>
                        <div className="material-review-item-head">
                          <Badge tone={review.decision === "approved" ? "green" : "red"}>
                            {review.decision === "approved" ? "审核通过" : "已退回"}
                          </Badge>
                          <small>
                            {formatBusinessTime(review.created_at)} ·{" "}
                            {review.reviewer_name || "审核人待核对"}
                          </small>
                        </div>
                        <p>{review.opinion || "未填写审核意见"}</p>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="inline-note">前次材料暂无审核记录。</p>
                )}
              </div>
            )}
          </div>
          <div className="material-inbox-preview">
            {preview.status === "loading" && <Loading />}
            {preview.status === "missing" && (
              <p className="inline-note">该材料只有台账记录，没有可预览的原件。</p>
            )}
            {preview.status === "error" && (
              <p className="inline-note" role="alert">
                {preview.message}
              </p>
            )}
            {preview.status === "unsupported" && (
              <p className="inline-note">
                当前文件类型暂不支持在线预览，请下载原件后使用本地应用查看。
              </p>
            )}
            {preview.status === "ready" && preview.kind === "pdf" && (
              <div className="material-preview-viewer pdf">
                <iframe
                  src={preview.url}
                  title={`${detail.file_name}预览`}
                />
              </div>
            )}
            {preview.status === "ready" && preview.kind === "image" && (
              <div className="material-preview-viewer image">
                <img
                  src={preview.url}
                  alt={`${detail.file_name}预览`}
                />
              </div>
            )}
            {preview.status === "ready" && preview.kind === "text" && (
              <div className="material-preview-viewer text">
                <pre>{preview.text}</pre>
              </div>
            )}
          </div>
          <div className="inline-note">
            个人原件仅按授权查阅和下载，不自动发送给模型，不自动进入知识库。
          </div>
          <div className="modal-actions">
            <button
              className="button secondary"
              disabled={!IS_LIVE && !detail.has_file}
              onClick={() => download(detail)}
            >
              <DownloadSimple size={17} />
              下载原件
            </button>
            <button
              className={canReviewSelected ? "button secondary" : "button primary"}
              disabled={receiptBusy}
              onClick={completeReview}
            >
              {receiptBusy ? "正在记录…" : "完成查阅"}
            </button>
            {canReviewSelected && (
              <>
                <button
                  className="button secondary"
                  onClick={() => {
                    setReviewError(null);
                    setReviewing({ material: detail, decision: "returned" });
                  }}
                >
                  退回补充
                </button>
                <button
                  className="button primary"
                  onClick={() => {
                    setReviewError(null);
                    setReviewing({ material: detail, decision: "approved" });
                  }}
                >
                  审核通过
                </button>
              </>
            )}
          </div>
        </Modal>
      )}
      {reviewing && (
        <Modal
          title={reviewing.decision === "approved" ? "审核通过个人材料" : "退回个人材料"}
          onClose={() => !reviewBusy && setReviewing(null)}
        >
          <form onSubmit={submitReview}>
            <p className="body-copy">
              {reviewing.material.title} · 提交人{" "}
              {w.members.find(
                (p) => p.id === (reviewing.material.profile_id || selected),
              )?.name || "—"}
            </p>
            <Field
              label={reviewing.decision === "approved" ? "审核意见（可选）" : "退回原因"}
              required={reviewing.decision === "returned"}
            >
              <textarea
                name="opinion"
                rows={4}
                maxLength={2000}
                required={reviewing.decision === "returned"}
                placeholder={
                  reviewing.decision === "approved"
                    ? "可填写核对情况或补充说明"
                    : "请说明需补充或修改的内容，本人可据此重交"
                }
              />
            </Field>
            {reviewError && <ErrorBox error={reviewError} />}
            <div className="inline-note">
              审核结果只作用于本次个人材料，不改变党员发展阶段或发展材料核验状态。
            </div>
            <div className="modal-actions">
              <button
                type="button"
                className="button secondary"
                disabled={reviewBusy}
                onClick={() => setReviewing(null)}
              >
                取消
              </button>
              <button className="button primary" disabled={reviewBusy}>
                {reviewBusy
                  ? "正在提交…"
                  : reviewing.decision === "approved"
                    ? "确认通过"
                    : "确认退回"}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </section>
  );
}

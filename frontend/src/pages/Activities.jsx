import { useEffect, useState } from "react";
import {
  Plus,
  PencilSimple,
  DownloadSimple,
  CalendarBlank,
  MapPin,
  UsersThree,
  Clock,
  FilePdf,
  Image,
  BookOpen,
  CheckCircle,
  ArrowRight,
  Flag,
  CaretRight,
  WarningCircle,
  CircleNotch,
  Trash,
  ShieldCheck,
  QrCode,
} from "@phosphor-icons/react";
import { useStore } from "../store";
import { useApp } from "../app-context";
import { backend, IS_LIVE, request } from "../api";
import { deleteDemoFile, getDemoFile, saveDemoFile } from "../demo-files";
import {
  MEETING_IMAGE_ACCEPT,
  MEETING_IMAGE_LIMIT,
  meetingImageSelectionError,
} from "../meeting-images";
import {
  activityInScope,
  scopedMeetings,
  scopedOrganizations,
  hasPermission,
} from "../roles";
import { roleApi } from "../role-api";
import { MeetingSigninModal } from "../components/MeetingSigninModal";
import { submitDemoMeeting } from "../role-actions";
import { newAudit } from "../role-data";
import {
  canManageCourses,
  canManageOffering,
  courseScopeOptions,
  createDemoCourse,
  publishDemoCourse,
  visibleDemoCourses,
} from "../demo-courses";
import { courses, DEPARTMENTS, organizations } from "../data";
import { meetingPayload } from "../contracts";
import {
  participantSummary,
  validateParticipantRows,
} from "../meeting-participants";
import {
  meetingIsFuture,
  transcriptSectionStatus,
} from "../meeting-minutes";
import { MeetingParticipantsEditor } from "../components/MeetingParticipantsEditor";
import { AgendaSourcesDialog } from "../components/AgendaSourcesDialog";
import { ExternalUpdatesDialog } from "../components/ExternalUpdatesDialog";
import { MeetingAgendaItemsDialog } from "../components/MeetingAgendaItemsDialog";
import { MeetingDecisionsDialog } from "../components/MeetingDecisionsDialog";
import { MeetingDocumentSettingsDialog } from "../components/MeetingDocumentSettingsDialog";
import { MeetingTemplateDialog } from "../components/MeetingTemplateDialog";
import { TopicSuggestionsDialog } from "../components/TopicSuggestionsDialog";
import {
  PageHeader,
  PanelTitle,
  Tabs,
  SearchInput,
  Select,
  Badge,
  Modal,
  Field,
  Empty,
  ErrorBox,
  Loading,
  downloadBlob,
} from "../components";
const TYPE_MAP = {
  支部大会: "branch_member_meeting",
  支委会: "branch_committee_meeting",
  党小组会: "party_group_meeting",
  党课: "party_lecture",
  组织生活会: "organizational_life_meeting",
};
const TYPE_NAMES = Object.fromEntries(
  Object.entries(TYPE_MAP).map(([k, v]) => [v, k]),
);
const DECISION_RESULTS = {
  approved: "同意",
  principled: "原则同意",
  rejected: "不同意",
  not_voted: "未表决",
};
const DEFAULT_DOCUMENT_SECTIONS = [
  ["notice", "会议通知"],
  ["agenda", "会议议题"],
  ["sources", "学习资料"],
  ["record", "会议记录"],
  ["decisions", "决议与表决"],
  ["footer", "说明"],
].map(([key, title]) => ({ key, title, enabled: true }));
const DEFAULT_DOCUMENT_LABELS = {
  meeting_time: "会议时间",
  location: "会议地点",
  host: "主持人",
  recorder: "记录人",
  attendance: "参加人数",
};
const SECTION_NUMERALS = "一二三四五六七八九十";
function escapeHtml(value) {
  return String(value ?? "").replace(
    /[&<>"']/g,
    (character) =>
      ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
      })[character],
  );
}
function defaultMeetingDate() {
  return new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10);
}
function meetingDateParts(value) {
  const match = String(value || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
  return match
    ? { day: match[3], month: `${Number(match[2])}月`, year: match[1] }
    : { day: "--", month: "日期待定", year: "" };
}
function meetingStatusTone(status) {
  return {
    待审核: "blue",
    待召开: "orange",
    已完成: "green",
    已归档: "green",
    已退回: "red",
  }[status] || "gray";
}
function normalizeMeeting(m) {
  return {
    ...m,
    date: m.scheduled_on,
    time: m.context?.meeting_time || m.time || "",
    type: TYPE_NAMES[m.activity_type] || "其他",
    activityType: m.activity_type,
    host: m.host,
    recorder: m.context?.recorder || m.recorder || "",
    location: m.context?.location || "待登记",
    organization: m.org_name || m.org_unit_id,
    orgId: m.org_unit_id,
    attended: (m.participants || []).filter((p) => p.attended).length,
    total: m.participants?.length || 0,
    status: m.archived_at
      ? "已归档"
      : m.review_status === "approved"
        ? "已完成"
        : m.review_status === "pending"
          ? "待审核"
          : m.review_status === "rejected"
            ? "已退回"
            : "待召开",
    agenda: m.context?.agenda || "",
    agendaItems: m.documents?.agenda_items || m.context?.agenda_items || [],
    decisions: m.documents?.decisions || m.context?.decisions || [],
    documentTemplate: m.context?.document_template || null,
    notice: m.documents?.notice || m.context?.notice || "",
    recordTemplate:
      m.documents?.record_template || m.context?.record_template || "",
    minutes: typeof m.transcript === "string" ? m.transcript : "",
    images: Array.isArray(m.context?.images)
      ? m.context.images
      : Array.isArray(m.images)
        ? m.images
        : [],
    revision: m.revision,
  };
}
function MeetingImage({ recordId, image, className = "", onClick }) {
  const { session } = useApp();
  const [state, setState] = useState({
    status: image?.data_url ? "ready" : "loading",
    url: image?.data_url || "",
  });
  useEffect(() => {
    let active = true;
    let objectUrl = "";
    if (!image?.id) {
      setState({ status: "error", url: "" });
      return () => {};
    }
    if (image.data_url) {
      setState({ status: "ready", url: image.data_url });
      return () => {};
    }
    setState({ status: "loading", url: "" });
    const ownerId = image.owner_id || recordId || session.user.id;
    const load = IS_LIVE
      ? backend.meetingImage(recordId, image.id)
      : getDemoFile(image.id, ownerId);
    load
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setState({ status: "ready", url: objectUrl });
      })
      .catch(() => {
        if (active) setState({ status: "error", url: "" });
      });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [recordId, image?.id, image?.owner_id, image?.data_url, session.user.id]);
  if (state.status === "loading")
    return (
      <div className={`meeting-image meeting-image-placeholder ${className}`}>
        <CircleNotch size={17} className="spin" />
        <span>加载图片</span>
      </div>
    );
  if (state.status === "error")
    return (
      <div className={`meeting-image meeting-image-placeholder ${className}`}>
        <Image size={18} />
        <span>图片读取失败</span>
      </div>
    );
  const content = (
    <img
      src={state.url}
      alt={image?.file_name || "会议现场图片"}
      loading="lazy"
    />
  );
  return onClick ? (
    <button
      type="button"
      className={`meeting-image ${className}`}
      onClick={onClick}
      aria-label={`查看${image?.file_name || "会议现场图片"}`}
    >
      {content}
    </button>
  ) : (
    <div className={`meeting-image ${className}`}>{content}</div>
  );
}
export function Meetings() {
  const { data, update, notify } = useStore();
  const { routeParams, session, navigate } = useApp();
  const [tab, setTab] = useState("会议管理");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(
    routeParams.id || data.meetings[0]?.id,
  );
  const [editing, setEditing] = useState(null);
  const [submitting, setSubmitting] = useState(null);
  const [submitCheck, setSubmitCheck] = useState(null);
  const [archiving, setArchiving] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [archiveStatus, setArchiveStatus] = useState({
    enabled: !IS_LIVE,
    reason: "",
  });
  const [formImages, setFormImages] = useState([]);
  const [participantRows, setParticipantRows] = useState([]);
  const [editorOrgId, setEditorOrgId] = useState("");
  const [editorType, setEditorType] = useState("支部大会");
  const [pendingImages, setPendingImages] = useState([]);
  const [removedImages, setRemovedImages] = useState([]);
  const [imageError, setImageError] = useState("");
  const [previewImage, setPreviewImage] = useState(null);
  const [externalOpen, setExternalOpen] = useState(false);
  const [topicOpen, setTopicOpen] = useState(false);
  const [agendaSources, setAgendaSources] = useState(null);
  const [agendaEditor, setAgendaEditor] = useState(null);
  const [decisionsEditor, setDecisionsEditor] = useState(null);
  const [rebuildOpen, setRebuildOpen] = useState(false);
  const [rebuildBusy, setRebuildBusy] = useState(false);
  const [rebuildError, setRebuildError] = useState(null);
  const [documentSettingsOpen, setDocumentSettingsOpen] = useState(false);
  const [templateOpen, setTemplateOpen] = useState(false);
  const [docTab, setDocTab] = useState("议题");
  const [statusFilter, setStatusFilter] = useState("全部");
  const [signinRecord, setSigninRecord] = useState(null);
  const [orgs, setOrgs] = useState(() =>
    IS_LIVE ? [] : scopedOrganizations(session),
  );
  const canOperateMeetings = ["branch_secretary", "organizer"].includes(
    session.user.role,
  );
  const canEdit =
    hasPermission(session, "meeting.manage") && canOperateMeetings;
  const canSubmit = canEdit && session.user.role === "branch_secretary";
  const canConfigureDocuments =
    IS_LIVE && session.user.role === "school_admin";
  const canManageExternal =
    IS_LIVE &&
    hasPermission(session, "knowledge.manage") &&
    session.user.role !== "system_admin";
  const canSuggestTopics = IS_LIVE && canEdit;
  function clearEditor() {
    pendingImages.forEach((item) => URL.revokeObjectURL(item.preview));
    setEditing(null);
    setSubmitCheck(null);
    setFormImages([]);
    setParticipantRows([]);
    setEditorOrgId("");
    setEditorType("支部大会");
    setPendingImages([]);
    setRemovedImages([]);
    setImageError("");
    setPreviewImage(null);
  }
  function closeEditor() {
    if (busy) return;
    clearEditor();
  }
  function openEditor(record = {}) {
    setEditing(record);
    setFormImages(Array.isArray(record.images) ? record.images : []);
    setParticipantRows(
      (Array.isArray(record.participants) ? record.participants : []).map(
        (person) => ({
          participant_id: String(person.participant_id || ""),
          name: person.name || "",
          stage: person.stage || "",
          org_name: person.org_name || "",
          attended:
            person.attended === true || person.attended === false
              ? person.attended
              : null,
          manual: Boolean(person.manual),
        }),
      ),
    );
    setEditorOrgId(record.orgId || orgs[0]?.id || "");
    setEditorType(TYPE_MAP[record.type] ? record.type : "支部大会");
    setPendingImages([]);
    setRemovedImages([]);
    setImageError("");
    setPreviewImage(null);
    setError(null);
  }
  function chooseImages(event) {
    const files = Array.from(event.target.files || []);
    event.target.value = "";
    const message = meetingImageSelectionError(
      files,
      formImages.length + pendingImages.length,
    );
    if (message) {
      setImageError(message);
      return;
    }
    setImageError("");
    setPendingImages((prev) => [
      ...prev,
      ...files.map((file) => ({
        id: crypto.randomUUID(),
        file,
        preview: URL.createObjectURL(file),
        name: file.name,
        size: file.size,
      })),
    ]);
  }
  function removePendingImage(id) {
    setPendingImages((prev) => {
      const item = prev.find((entry) => entry.id === id);
      if (item) URL.revokeObjectURL(item.preview);
      return prev.filter((entry) => entry.id !== id);
    });
  }
  function removeExistingImage(image) {
    setFormImages((prev) => prev.filter((entry) => entry.id !== image.id));
    setRemovedImages((prev) =>
      prev.some((entry) => entry.id === image.id) ? prev : [...prev, image],
    );
  }
  async function load() {
    if (!IS_LIVE) return;
    setBusy(true);
    try {
      const [res, options] = await Promise.all([
        backend.meetings(),
        request("/meeting/org-units"),
      ]);
      const items = (res.items || []).map(normalizeMeeting);
      update("meetings", items);
      setSelected((prev) =>
        items.some((m) => m.id === prev) ? prev : items[0]?.id,
      );
      setOrgs(options.items || []);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    load();
  }, []);
  useEffect(() => {
    if (!IS_LIVE) return;
    let active = true;
    backend
      .archiveStatus()
      .then((value) => {
        if (active)
          setArchiveStatus({
            enabled: Boolean(value?.enabled),
            reason: value?.reason || "",
          });
      })
      .catch(() => {
        if (active)
          setArchiveStatus({
            enabled: false,
            reason:
              "暂时无法读取学校电子记录效力确认状态，请刷新后重试；确认前归档与正式导出不可用。",
          });
      });
    return () => {
      active = false;
    };
  }, [session.user.id]);
  useEffect(() => {
    setDocTab("议题");
  }, [selected]);
  const scopedRecords = scopedMeetings(data, session, IS_LIVE).filter(
    (m) =>
      m.title.includes(query) &&
      (tab === "课程管理"
        ? m.type === "党课"
        : tab === "记录管理"
          ? m.status !== "待召开"
          : true),
  );
  const statusFilters = ["全部", "待召开", "待审核", "已完成", "已归档", "已退回"];
  const statusCounts = Object.fromEntries(
    statusFilters.map((status) => [
      status,
      status === "全部"
        ? scopedRecords.length
        : scopedRecords.filter((m) => m.status === status).length,
    ]),
  );
  const filtered = scopedRecords.filter(
    (m) => statusFilter === "全部" || m.status === statusFilter,
  );
  const current = filtered.find((m) => m.id === selected) || filtered[0];
  const currentOrgName = current
    ? orgs.find((org) => org.id === current.orgId)?.name ||
      (/^[0-9a-f-]{36}$/i.test(current.organization || "")
        ? "所属支部"
        : current.organization) ||
      "所属支部"
    : "";
  const currentEditable = Boolean(
    current && canEdit && ["待召开", "已退回"].includes(current.status),
  );
  const currentIsFuture = current ? meetingIsFuture(current.date) : false;
  const currentMinuteChecks = current
    ? transcriptSectionStatus(current.minutes, current.activityType)
    : [];
  const imageCount = formImages.length + pendingImages.length;
  async function submitReview(e) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const reason = new FormData(e.currentTarget).get("reason").trim();
      const latest = data.meetings.find((m) => m.id === submitting.id);
      const record = IS_LIVE
        ? normalizeMeeting(
            await roleApi.meetingAction(
              submitting.id,
              "submit",
              submitting.revision,
              reason,
            ),
          )
        : submitDemoMeeting(session, latest, submitting.revision, reason);
      update("meetings", (prev) =>
        prev.map((m) => (m.id === record.id ? record : m)),
      );
      if (!IS_LIVE)
        update("auditEntries", (prev) => [
          newAudit(session.user, "提交会议纪要审核", "meeting", record.id),
          ...prev,
        ]);
      setSubmitting(null);
      notify("已提交，请由另一位授权人员审核");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  async function recordAction(action, record, reason) {
    setBusy(true);
    setError(null);
    try {
      const next = normalizeMeeting(await roleApi.meetingAction(record.id, action, record.revision, reason));
      update("meetings", prev => prev.map(item => item.id === next.id ? next : item));
      setArchiving(null);
      notify(
        {
          archive: "会议纪要已归档",
          "generate-agenda": "会议通知、议题单和记录模板已生成，请核对最新资料与实际情况",
          "generate-minutes": "已从原文提取纪要，请核对后提交审核",
        }[action] || "会议记录已更新",
      );
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  async function save(e) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const pending = [...pendingImages];
    const removed = [...removedImages];
    setBusy(true);
    setError(null);
    setImageError("");
    try {
      const chosen = orgs.find(
        (o) => o.id === (form.get("orgId") || editing.orgId),
      );
      if (!chosen)
        throw new Error(
          "当前账号没有可创建会议的组织，请联系管理员核对授权范围。",
        );
      const title = String(form.get("title") || "").trim();
      const host = String(form.get("host") || "").trim();
      if (!title || !host)
        throw new Error("会议主题和主持人不能为空。");
      const participantPayload = validateParticipantRows(participantRows);
      const participantsSummary = participantSummary(participantRows);
      const values = {
        title,
        date: form.get("date"),
        time: form.get("time"),
        type: form.get("type") || editing.type,
        activityType: TYPE_MAP[form.get("type") || editing.type],
        host,
        location: String(form.get("location") || "未登记").trim(),
        recorder: String(form.get("recorder") || "").trim(),
        orgId: chosen.id,
        organization: chosen.name,
        agenda: form.get("agenda").trim(),
        minutes: form.get("minutes")?.trim() || "",
        attended: participantsSummary.attended,
        total: participantsSummary.total,
        participants: participantPayload,
        ...(IS_LIVE ? { heldOn: form.get("held_on") || undefined } : {}),
      };
      if (values.attended > values.total)
        throw new Error("实到人数不能大于应到人数。");
      let record = {
        ...editing,
        ...values,
        images: [...formImages],
        id: editing.id || crypto.randomUUID(),
        status: editing.status || "待召开",
        revision: (editing.revision || 0) + 1,
      };
      if (IS_LIVE) {
        const body = meetingPayload(values, editing);
        record = normalizeMeeting(
          await (editing.id
            ? backend.updateMeeting(editing.id, body)
            : backend.createMeeting(body)),
        );
        const remainingPending = [...pending];
        const remainingRemoved = [...removed];
        const imageReason = editing.id
          ? "调整会议现场图片"
          : "登记会议现场图片";
        try {
          for (const image of removed) {
            record = normalizeMeeting(
              await backend.deleteMeetingImage(
                record.id,
                image.id,
                record.revision,
                imageReason,
              ),
            );
            const index = remainingRemoved.findIndex(
              (entry) => entry.id === image.id,
            );
            if (index >= 0) remainingRemoved.splice(index, 1);
          }
          for (const image of pending) {
            record = normalizeMeeting(
              await backend.uploadMeetingImage(
                record.id,
                image.file,
                record.revision,
                imageReason,
              ),
            );
            const index = remainingPending.findIndex(
              (entry) => entry.id === image.id,
            );
            if (index >= 0) remainingPending.splice(index, 1);
          }
        } catch (err) {
          // 文字内容已经落库，保留可继续重试的图片状态，避免重复新建会议。
          update("meetings", (prev) =>
            editing.id
              ? prev.map((m) => (m.id === record.id ? record : m))
              : [record, ...prev],
          );
          setSelected(record.id);
          setEditing(record);
          setFormImages(Array.isArray(record.images) ? record.images : []);
          setPendingImages(remainingPending);
          setRemovedImages(remainingRemoved);
          setImageError(
            "会议文字内容已保存，但部分现场图片未完成，请核对后重试。",
          );
          throw err;
        }
      } else {
        const savedImages = [];
        for (const item of pending) {
          await saveDemoFile(item.id, record.id, item.file);
          savedImages.push({
            id: item.id,
            file_name: item.name,
            size: item.size,
            content_type: item.file.type || "application/octet-stream",
            owner_id: record.id,
            uploaded_at: new Date().toISOString(),
            uploaded_by: session.user.id,
          });
        }
        for (const image of removed) {
          try {
            await deleteDemoFile(image.id, image.owner_id || record.id);
          } catch {
            // 记录引用已经移除，浏览器文件清理失败不阻断本次保存。
          }
        }
        record = { ...record, images: [...formImages, ...savedImages] };
      }
      update("meetings", (prev) =>
        editing.id
          ? prev.map((m) => (m.id === editing.id ? record : m))
          : [record, ...prev],
      );
      setSelected(record.id);
      setQuery("");
      clearEditor();
      notify(
        pending.length || removed.length
          ? "会议记录及现场图片已保存"
          : "会议记录已保存",
      );
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  function exportRecord() {
    const materials = (current.sources || [])
      .map((source, index) => {
        const date = source.effective_date
          ? ` · ${String(source.effective_date).slice(0, 10)}`
          : "";
        return `${index + 1}. ${source.title}（${source.issuer || "来源待补"}${date}）${
          source.source_url ? `\n   原文：${source.source_url}` : ""
        }`;
      })
      .join("\n");
    downloadBlob(
      new Blob(
        [
          `${current.title}\n\n会议类型：${current.type}\n召开时间：${current.date} ${current.time}\n召开地点：${current.location}\n主持人：${current.host}\n记录人：${current.recorder || "待登记"}\n参会人数：${current.attended}/${current.total}\n\n会议通知\n${current.notice || "尚未生成"}\n\n会议议题\n${current.agenda || "尚未登记"}\n\n学习资料\n${materials || "暂无学习资料"}\n\n会议记录\n${current.minutes || "尚未登记"}\n\n${IS_LIVE ? "" : "本文件为工作记录，归档效力以学校制度及审核结果为准。"}`,
        ],
        { type: "text/plain;charset=utf-8" },
      ),
      `${current.title}.txt`,
    );
    notify("会议文书已导出");
  }

  async function exportDocx() {
    try {
      const blob = await backend.exportMeetingDocx(current.id);
      downloadBlob(blob, `${current.title}-会议文书.docx`);
      notify("会议文书 Word 已导出");
    } catch (failure) {
      setError(failure);
    }
  }

  async function exportArchive() {
    try {
      const data = await backend.exportMeetingArchive(current.id);
      downloadBlob(
        new Blob([JSON.stringify(data, null, 2)], {
          type: "application/json;charset=utf-8",
        }),
        `${current.title}-正式归档记录.json`,
      );
      notify("正式归档记录已导出");
    } catch (failure) {
      setError(failure);
    }
  }

  function printRecord() {
    const sources = (current.sources || [])
      .map(
        (source) =>
          `<li>${escapeHtml(source.title)}<br><small>${escapeHtml(
            source.issuer || "来源待补",
          )}${source.effective_date ? ` · ${escapeHtml(String(source.effective_date).slice(0, 10))}` : ""}${
            source.source_url
              ? `<br>${escapeHtml(source.source_url)}`
              : ""
          }</small></li>`,
      )
      .join("");
    const decisions = (current.decisions || [])
      .map(
        (item, index) =>
          `<article><h3>${index + 1}. ${escapeHtml(item.title)}</h3>` +
          `<p>结果：${escapeHtml(DECISION_RESULTS[item.result] || item.result || "未表决")}；` +
          `同意 ${Number(item.agree_count) || 0} 票，反对 ${Number(item.oppose_count) || 0} 票，` +
          `弃权 ${Number(item.abstain_count) || 0} 票</p>` +
          `${item.note ? `<p>说明：${escapeHtml(item.note)}</p>` : ""}</article>`,
      )
      .join("");
    const template = current.documentTemplate || {};
    const layoutSections =
      template.sections?.length > 0 ? template.sections : DEFAULT_DOCUMENT_SECTIONS;
    const labels = { ...DEFAULT_DOCUMENT_LABELS, ...(template.labels || {}) };
    const content = {
      notice: `<pre>${escapeHtml(current.notice || "尚未生成会议通知")}</pre>`,
      agenda: `<pre>${escapeHtml(current.agenda || "尚未登记会议议题")}</pre>`,
      sources: sources ? `<ul>${sources}</ul>` : "<p>暂无学习资料</p>",
      record: `<pre>${escapeHtml(current.minutes || "会议尚未召开，暂无会议记录")}</pre>`,
      decisions: decisions || "<p>尚未登记决议或表决结果</p>",
      footer:
        '<p class="note">本文件由系统按当前登记内容生成，不替代真实会议记录；正式效力以学校审核和归档结果为准。</p>',
    };
    const sectionsHtml = layoutSections
      .filter((section) => section.enabled)
      .map((section, index) => {
        const numeral = SECTION_NUMERALS[index] || String(index + 1);
        return `<h2>${numeral}、${escapeHtml(section.title)}</h2>${content[section.key] || ""}`;
      })
      .join("");
    const html = `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>${escapeHtml(current.title)} · 会议文书</title>
<style>
body{font-family:"SimSun","宋体",serif;line-height:1.9;color:#111;max-width:820px;margin:36px auto;padding:0 28px;}
h1{text-align:center;font-size:24px;margin-bottom:4px;} .sub{text-align:center;color:#555;margin-top:0;}
h2{font-size:16px;border-bottom:1px solid #bbb;padding-bottom:5px;margin-top:24px;}
pre{font-family:inherit;white-space:pre-wrap;word-break:break-word;margin:8px 0;}
ul{padding-left:22px;} li{margin:8px 0;} small{color:#555;}
.meta{display:grid;grid-template-columns:110px minmax(0,1fr);gap:4px 12px;font-size:14px;}
.note{font-size:12px;color:#666;margin-top:28px;border-top:1px solid #ccc;padding-top:10px;}
@media print{body{margin:0;max-width:none;} @page{margin:18mm;}}
</style></head><body>
<h1>${escapeHtml(current.title)}</h1><p class="sub">会议文书</p>
<div class="meta">
<div>会议类型</div><div>${escapeHtml(current.type)}</div>
<div>${escapeHtml(labels.meeting_time)}</div><div>${escapeHtml(current.date)} ${escapeHtml(current.time)}</div>
<div>${escapeHtml(labels.location)}</div><div>${escapeHtml(current.location)}</div>
<div>${escapeHtml(labels.host)}</div><div>${escapeHtml(current.host)}</div>
<div>${escapeHtml(labels.recorder)}</div><div>${escapeHtml(current.recorder || "待登记")}</div>
<div>${escapeHtml(labels.attendance)}</div><div>${current.attended} / ${current.total} 人</div>
</div>
${sectionsHtml}
<script>window.onload=()=>{window.print();}; window.onafterprint=()=>{window.close();};</script>
</body></html>`;
    const printWindow = window.open("", "_blank");
    if (!printWindow) {
      notify("浏览器阻止了打印窗口，请允许弹出窗口后重试。");
      return;
    }
    printWindow.opener = null;
    printWindow.document.write(html);
    printWindow.document.close();
  }

  async function rebuildDocuments(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const reason = String(form.get("reason") || "").trim();
    if (!reason) {
      setRebuildError(new Error("请填写本次批量重建说明。"));
      return;
    }
    setRebuildBusy(true);
    setRebuildError(null);
    try {
      const result = await backend.rebuildMeetingDocuments({
        org_unit_id: String(form.get("org_unit_id") || "") || undefined,
        mode: form.get("mode"),
        reason,
      });
      setRebuildOpen(false);
      await load();
      notify(
        result.count
          ? `已重建 ${result.count} 条草稿会议文书，请逐条核对`
          : "当前没有需要重建的草稿会议文书",
      );
    } catch (failure) {
      setRebuildError(failure);
    } finally {
      setRebuildBusy(false);
    }
  }

  return (
    <section className="panel workspace-panel meetings-page">
      <PageHeader
        title="三会一课"
        subtitle={
          session.user.role === "organizer"
            ? "登记会议信息与文书，提交审核由支部书记办理"
            : session.user.role === "branch_secretary"
              ? "创建会议、核对记录并提交审核"
              : "查阅组织生活记录、审核状态与归档文书"
        }
        action={
          canManageExternal ||
          canSuggestTopics ||
          canConfigureDocuments ||
          (IS_LIVE && canEdit) ? (
            <div className="page-header-actions meeting-page-actions">
              {canConfigureDocuments && (
                <>
                  <button
                    type="button"
                    className="button secondary"
                    onClick={() => setDocumentSettingsOpen(true)}
                  >
                    文书设置
                  </button>
                  <button
                    type="button"
                    className="button secondary"
                    onClick={() => setTemplateOpen(true)}
                  >
                    文书模板
                  </button>
                </>
              )}
              {canManageExternal && (
                <button
                  type="button"
                  className="button secondary"
                  onClick={() => setExternalOpen(true)}
                >
                  最新资料
                </button>
              )}
              {canSuggestTopics && (
                <button
                  type="button"
                  className="button secondary"
                  onClick={() => setTopicOpen(true)}
                >
                  推荐主题
                </button>
              )}
              {IS_LIVE && canEdit && (
                <details className="meeting-overflow">
                  <summary className="button secondary">更多</summary>
                  <div className="meeting-overflow-menu">
                    <button
                      type="button"
                      onClick={() => {
                        setRebuildError(null);
                        setRebuildOpen(true);
                      }}
                    >
                      批量重建草稿文书
                    </button>
                  </div>
                </details>
              )}
            </div>
          ) : undefined
        }
      />
      <Tabs
        items={["会议管理", "课程管理", "记录管理", "统计分析"]}
        active={tab}
        onChange={setTab}
      />
      {error && !editing && <ErrorBox error={error} retry={load} />}
      <div className="meeting-workbench">
        <aside className="meeting-queue">
          <div className="meeting-queue-head">
            <div>
              <span className="meeting-queue-label">会议队列</span>
              <strong>{filtered.length} 场</strong>
            </div>
            {canEdit && (
              <button
                type="button"
                className="button primary meeting-queue-new"
                onClick={() => openEditor({})}
              >
                <Plus size={15} />
                新增会议
              </button>
            )}
          </div>
          <SearchInput
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索会议名称"
          />
          <div className="meeting-status-filter" role="tablist" aria-label="按状态筛选">
            {statusFilters.map((status) => (
              <button
                key={status}
                type="button"
                role="tab"
                aria-selected={statusFilter === status}
                className={statusFilter === status ? "active" : ""}
                onClick={() => setStatusFilter(status)}
              >
                {status}
                <span>{statusCounts[status]}</span>
              </button>
            ))}
          </div>
          <div className="meeting-record-stack">
            {filtered.map((m) => {
              const parts = meetingDateParts(m.date);
              return (
                <button
                  key={m.id}
                  type="button"
                  className={`meeting-record ${current?.id === m.id ? "active" : ""}`}
                  onClick={() => setSelected(m.id)}
                >
                  <span className="meeting-record-date">
                    <strong>{parts.day}</strong>
                    <small>{parts.month}</small>
                  </span>
                  <span className="meeting-record-main">
                    <span className="meeting-record-top">
                      <span className="meeting-record-type">{m.type}</span>
                      <Badge tone={meetingStatusTone(m.status)}>{m.status}</Badge>
                    </span>
                    <strong className="meeting-record-title">{m.title}</strong>
                    <span className="meeting-record-meta">
                      <Clock size={12} />
                      {m.time || "时间待定"}
                      {m.location ? (
                        <>
                          <span>·</span>
                          {m.location}
                        </>
                      ) : null}
                    </span>
                  </span>
                  <CaretRight size={14} className="meeting-record-chevron" />
                </button>
              );
            })}
            {!filtered.length && !busy && (
              <Empty
                title="暂无会议记录"
                description="调整筛选条件，或新建一条会议计划。"
              />
            )}
            {busy && !editing && <Loading />}
          </div>
          {canEdit && (
            <div className="meeting-queue-guide">
              <div className="meeting-queue-guide-head">
                <span>办理提示</span>
                <Flag size={14} />
              </div>
              <ol>
                {session.user.role === "organizer" ? (
                  <>
                    <li>登记会议信息、参会人员和现场记录</li>
                    <li>生成并核对会议文书</li>
                    <li>交支部书记提交审核</li>
                  </>
                ) : (
                  <>
                    <li>创建会议并核对会议资料</li>
                    <li>填写真实记录并提交审核</li>
                    <li>审核通过后确认归档</li>
                  </>
                )}
              </ol>
              <p>批量重建只处理草稿文书，不覆盖已审核记录。</p>
            </div>
          )}
        </aside>
        <div className="meeting-detail">
          {tab === "统计分析" ? (
            <div className="meeting-statistics">
              <div className="meeting-statistics-head">
                <PanelTitle title="组织生活概况" />
                <p>仅统计当前已加载记录，年度频次以完整的组织生活台账为准。</p>
              </div>
              <div className="meeting-stat-grid">
                {["支部大会", "支委会", "党小组会", "党课"].map((t) => (
                  <div key={t}>
                    <span>{t}</span>
                    <strong>
                      {
                        scopedMeetings(data, session, IS_LIVE).filter(
                          (m) => m.type === t,
                        ).length
                      }
                    </strong>
                    <small>次会议</small>
                  </div>
                ))}
              </div>
            </div>
          ) : current ? (
            <>
              <header className="meeting-detail-header">
                <div className="meeting-detail-kicker">
                  <Badge tone={meetingStatusTone(current.status)}>{current.status}</Badge>
                  <span>{current.type}</span>
                  <span className="meeting-kicker-dot">·</span>
                  <span>{currentOrgName}</span>
                </div>
                <div className="meeting-detail-title-row">
                  <div>
                    <h2>{current.title}</h2>
                    <p>
                      {current.date}
                      {current.time ? ` · ${current.time}` : ""}
                      {current.location ? ` · ${current.location}` : ""}
                    </p>
                  </div>
                  <div className="meeting-detail-actions">
                    {canSubmit && currentEditable && (
                      <button
                        className="button primary"
                        disabled={busy || !current.minutes?.trim()}
                        onClick={() => {
                          setError(null);
                          if (current.missing?.length) {
                            setSubmitCheck(current);
                            return;
                          }
                          setSubmitting(current);
                        }}
                      >
                        提交审核
                      </button>
                    )}
                    {currentEditable && (
                      <button
                        className={canSubmit ? "button secondary" : "button primary"}
                        onClick={() => openEditor(current)}
                      >
                        <PencilSimple size={15} />
                        编辑会议记录
                      </button>
                    )}
                    {IS_LIVE &&
                      hasPermission(session, "meeting.archive") &&
                      current.review_status === "approved" &&
                      !current.archived_at && (
                        <button
                          className="button primary"
                          disabled={busy || !archiveStatus.enabled}
                          title={
                            archiveStatus.enabled
                              ? ""
                              : archiveStatus.reason ||
                                "学校尚未确认电子记录效力，暂不能归档"
                          }
                          onClick={() => {
                            if (!archiveStatus.enabled) return;
                            setArchiving(current);
                            setError(null);
                          }}
                        >
                          确认归档
                        </button>
                      )}
                    {IS_LIVE && canOperateMeetings && (
                      <button
                        className="button secondary"
                        title="生成活动签到二维码，投影到大屏供党员扫码"
                        onClick={() => setSigninRecord(current)}
                      >
                        <QrCode size={15} />
                        签到二维码
                      </button>
                    )}
                    <button
                      className="button secondary"
                      title={
                        IS_LIVE
                          ? "导出会议通知、议题、记录和决议；不代表已归档或正式归档导出"
                          : ""
                      }
                      onClick={IS_LIVE ? exportDocx : exportRecord}
                    >
                      <DownloadSimple size={15} />
                      {IS_LIVE ? "导出会议文书" : "导出记录"}
                    </button>
                    {IS_LIVE && current.archived_at && archiveStatus.enabled && (
                      <button
                        className="button secondary"
                        title="导出已归档记录、修订版本和电子记录效力确认证据"
                        onClick={exportArchive}
                      >
                        <ShieldCheck size={15} />
                        导出正式归档记录
                      </button>
                    )}
                    <button className="button secondary" onClick={printRecord}>
                      <FilePdf size={15} />
                      打印 / PDF
                    </button>
                  </div>
                </div>
                {canEdit && !canSubmit && ["待召开", "已退回"].includes(current.status) && (
                  <div className="meeting-role-note">
                    <CheckCircle size={15} />
                    组织员可登记和维护草稿，提交审核由支部书记办理。
                  </div>
                )}
              </header>
              {IS_LIVE && !current.archived_at && !archiveStatus.enabled && (
                <div className="meeting-archive-note" role="status">
                  <WarningCircle size={16} />
                  <div>
                    <strong>归档前置条件未满足</strong>
                    <span>
                      {archiveStatus.reason ||
                        "学校组织部门尚未确认电子记录效力，归档、历史归档查询及导出暂不可用。"}
                    </span>
                    {session.user.role === "school_admin" ? (
                      <button
                        type="button"
                        className="text-button link"
                        onClick={() => navigate("school-rules")}
                      >
                        去学校业务参数确认
                      </button>
                    ) : (
                      <span>
                        请联系学校管理员在“校级管理 → 学校业务参数”登记确认依据。
                      </span>
                    )}
                  </div>
                </div>
              )}
              <div className="meeting-facts">
                <div>
                  <CalendarBlank size={16} />
                  <span>会议时间</span>
                  <strong>
                    {current.date}
                    {current.time ? ` · ${current.time}` : ""}
                  </strong>
                </div>
                <div>
                  <MapPin size={16} />
                  <span>会议地点</span>
                  <strong>{current.location}</strong>
                </div>
                <div>
                  <UsersThree size={16} />
                  <span>主持人</span>
                  <strong>{current.host}</strong>
                </div>
                <div>
                  <PencilSimple size={16} />
                  <span>记录人</span>
                  <strong>{current.recorder || "待登记"}</strong>
                </div>
                <div>
                  <UsersThree size={16} />
                  <span>参会人数</span>
                  <strong>
                    {current.total
                      ? `${current.attended} / ${current.total} 人`
                      : "待登记"}
                  </strong>
                </div>
                {IS_LIVE && (
                  <div>
                    <CalendarBlank size={16} />
                    <span>实际召开</span>
                    <strong>{current.held_on || "待登记"}</strong>
                  </div>
                )}
              </div>
              {IS_LIVE && current.missing?.length > 0 && (
                <div className="meeting-check-note">
                  <WarningCircle size={16} />
                  <div>
                    <strong>{currentIsFuture ? "会议尚未召开" : "资料核对"}</strong>
                    <p>{current.missing.join("；")}。</p>
                    <p>
                      {currentIsFuture
                        ? `会议计划在 ${current.date} 召开，实际召开日期和纪要在会前不能补录，请在会议结束后办理。`
                        : "请逐项核对实际情况，保存原始记录后提取纪要；系统不会自动补写纪要内容。"}
                    </p>
                    <div className="meeting-check-actions">
                      {currentEditable && (
                        <button
                          type="button"
                          className="text-button"
                          onClick={() => openEditor(current)}
                        >
                          编辑会议记录
                        </button>
                      )}
                      <button
                        type="button"
                        className="text-button"
                        onClick={() => setDocTab("记录")}
                      >
                        查看原始记录
                      </button>
                    </div>
                  </div>
                </div>
              )}
              <section className="meeting-documents">
                <div className="meeting-documents-head">
                  <div>
                    <h3>会议文书</h3>
                    <p>按会议实际情况登记和核对，文书不作为会议已经召开的证明。</p>
                  </div>
                  {IS_LIVE && currentEditable && (
                    <button
                      type="button"
                      className="button secondary"
                      disabled={busy}
                      onClick={() => setAgendaSources(current)}
                    >
                      用最新资料生成文书
                    </button>
                  )}
                </div>
                <div className="meeting-document-tabs" role="tablist" aria-label="会议文书">
                  {[
                    ["议题", "会议议题"],
                    ["资料", "学习资料"],
                    ["通知", "会议通知"],
                    ["记录", "会议记录"],
                    ["决议", "决议与表决"],
                    ["模板", "记录模板"],
                  ].map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      role="tab"
                      aria-selected={docTab === key}
                      className={docTab === key ? "active" : ""}
                      onClick={() => setDocTab(key)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <div className="meeting-document-panel">
                  {docTab === "议题" && (
                    <>
                      <div className="meeting-doc-section-head">
                        <div>
                          <h4>会议议题</h4>
                          <p>
                            {current.agendaItems?.length
                              ? `${current.agendaItems.length} 个议题条目`
                              : current.agenda
                                ? "已生成议程文本，可继续补充议题条目"
                                : "尚未登记议题条目"}
                          </p>
                        </div>
                        {IS_LIVE && currentEditable && (
                          <button
                            type="button"
                            className="button secondary"
                            disabled={busy}
                            onClick={() => setAgendaEditor(current)}
                          >
                            编辑议题条目
                          </button>
                        )}
                      </div>
                      {current.agendaItems?.length > 0 && (
                        <div className="meeting-agenda-types">
                          {current.agendaItems.map((item, index) => (
                            <Badge tone="blue" key={`${item.type}-${index}`}>
                              {item.type}
                              {item.decision_required ? " · 需表决" : ""}
                            </Badge>
                          ))}
                        </div>
                      )}
                      <pre className="agenda-box meeting-paper">
                        {current.agenda || "尚未登记会议议题"}
                      </pre>
                    </>
                  )}
                  {docTab === "资料" && (
                    <>
                      <div className="meeting-doc-section-head">
                        <div>
                          <h4>学习资料</h4>
                          <p>只列名称、来源和日期，详细内容请查阅原文。</p>
                        </div>
                      </div>
                      {current.sources?.length > 0 ? (
                        <ul className="meeting-source-list">
                          {current.sources.map((source, index) => (
                            <li key={`${source.doc_id}-${index}`}>
                              {source.source_url ? (
                                <a
                                  href={source.source_url}
                                  target="_blank"
                                  rel="noreferrer"
                                >
                                  {source.title}
                                </a>
                              ) : (
                                source.title
                              )}
                              <small>
                                {source.issuer}
                                {source.effective_date
                                  ? ` · ${String(source.effective_date).slice(0, 10)}`
                                  : ""}
                              </small>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="meeting-doc-empty">
                          暂无学习资料。可由院系或学校管理员在“最新资料”中审核采用后，再生成会议文书。
                        </p>
                      )}
                    </>
                  )}
                  {docTab === "通知" && (
                    <>
                      <div className="meeting-doc-section-head">
                        <div>
                          <h4>会议通知</h4>
                          <p>会前通知和参会要求，按实际安排核对。</p>
                        </div>
                      </div>
                      {current.notice ? (
                        <pre className="agenda-box meeting-paper">{current.notice}</pre>
                      ) : (
                        <p className="meeting-doc-empty">
                          尚未生成会议通知。可点击“用最新资料生成文书”后核对。
                        </p>
                      )}
                    </>
                  )}
                  {docTab === "记录" && (
                    <>
                      <div className="meeting-doc-section-head">
                        <div>
                          <h4>会议记录</h4>
                          <p>只登记真实会议内容，提交审核前须逐项核对。</p>
                        </div>
                        {IS_LIVE && currentEditable && (
                          <button
                            type="button"
                            className="button secondary"
                            disabled={busy || !current.minutes?.trim()}
                            onClick={() =>
                              recordAction(
                                "generate-minutes",
                                current,
                                "根据已核对原始会议记录提取纪要",
                              )
                            }
                          >
                            提取纪要
                          </button>
                        )}
                      </div>
                      {currentMinuteChecks.some((item) => !item.found) && (
                        <div className="meeting-minute-check">
                          <div className="meeting-minute-check-head">
                            <div>
                              <strong>纪要标签检查</strong>
                              <span>提取只读取“标签：内容”开头的行</span>
                            </div>
                            {currentEditable && (
                              <button
                                type="button"
                                className="text-button"
                                onClick={() => openEditor(current)}
                              >
                                补录原文
                              </button>
                            )}
                          </div>
                          <div className="meeting-minute-check-tags">
                            {currentMinuteChecks.map((item) => (
                              <span
                                key={item.key}
                                className={item.found ? "found" : "missing"}
                              >
                                {item.found ? "已找到" : "未找到"} {item.label}
                              </span>
                            ))}
                          </div>
                          <p>
                            {current.minutes
                              ? `原始记录中尚未找到：${currentMinuteChecks
                                  .filter((item) => !item.found)
                                  .map((item) => item.label)
                                  .join("、")}。请按实际内容补充对应标签，系统不会自动推断。`
                              : "原始记录尚未填写，会议结束后请按实际情况登记。"}
                          </p>
                        </div>
                      )}
                      {current.minutes ? (
                        <pre className="agenda-box meeting-paper">{current.minutes}</pre>
                      ) : (
                        <p className="meeting-doc-empty">
                          会议尚未召开，暂无会议记录。会议结束后请按实际情况填写，不使用模板代替真实记录。
                        </p>
                      )}
                    </>
                  )}
                  {docTab === "决议" && (
                    <>
                      <div className="meeting-doc-section-head">
                        <div>
                          <h4>决议与表决</h4>
                          <p>按真实会议情况登记，不由会议文本自动推断。</p>
                        </div>
                        {IS_LIVE && currentEditable && (
                          <button
                            type="button"
                            className="button secondary"
                            disabled={busy}
                            onClick={() => setDecisionsEditor(current)}
                          >
                            编辑决议与表决
                          </button>
                        )}
                      </div>
                      {current.decisions?.length > 0 ? (
                        <div className="meeting-decision-list">
                          {current.decisions.map((item, index) => (
                            <article key={`${item.title}-${index}`}>
                              <div className="meeting-decision-title">
                                <h4>{item.title}</h4>
                                <Badge tone={item.result === "approved" ? "green" : "gray"}>
                                  {DECISION_RESULTS[item.result] || item.result}
                                </Badge>
                              </div>
                              <p>
                                同意 {item.agree_count || 0} 票 · 反对{" "}
                                {item.oppose_count || 0} 票 · 弃权{" "}
                                {item.abstain_count || 0} 票
                              </p>
                              {item.note && <p className="meeting-decision-note">{item.note}</p>}
                            </article>
                          ))}
                        </div>
                      ) : (
                        <p className="meeting-doc-empty">
                          尚未登记决议和表决结果。由组织人员点击“编辑决议与表决”按真实会议情况填写。
                        </p>
                      )}
                    </>
                  )}
                  {docTab === "模板" && (
                    <>
                      <div className="meeting-doc-section-head">
                        <div>
                          <h4>记录模板</h4>
                          <p>只提供格式和待填项目，不代表会议已经召开。</p>
                        </div>
                      </div>
                      <pre className="agenda-box meeting-paper">
                        {current.recordTemplate || "暂无可用的会议记录模板"}
                      </pre>
                      <p className="meeting-doc-empty">
                        模板不能代替真实发言、表决结果和会议决议，正式记录仍须人工填写和审核。
                      </p>
                    </>
                  )}
                </div>
              </section>
              <section className="meeting-images-block">
                <div className="meeting-images-heading">
                  <div>
                    <h3>现场图片</h3>
                    <span>{current.images?.length || 0} 张</span>
                  </div>
                </div>
                {current.images?.length ? (
                  <div className="meeting-image-grid">
                    {current.images.map((image) => (
                      <MeetingImage
                        key={image.id}
                        recordId={current.id}
                        image={image}
                        onClick={() =>
                          setPreviewImage({
                            recordId: current.id,
                            image,
                          })
                        }
                      />
                    ))}
                  </div>
                ) : (
                  <p className="meeting-images-empty">
                    尚未上传现场图片
                    {currentEditable ? "，可在编辑会议记录时补充。" : "。"}
                  </p>
                )}
              </section>
              <div className="meeting-source-note">
                <CheckCircle size={15} />
                {current.status === "已归档"
                  ? "已归档记录只读，可在“已归档”筛选中回看历史，并导出含版本和确认证据的正式归档记录。"
                  : "会议记录需经人工审核后归档。"}
              </div>
            </>
          ) : (
            <div className="meeting-detail-empty">
              <Empty title="请选择或新建会议" />
            </div>
          )}
        </div>
      </div>
      {submitCheck && (
        <Modal
          title="提交审核前请核对"
          onClose={() => !busy && setSubmitCheck(null)}
        >
          <h3 className="review-title">{submitCheck.title}</h3>
          {meetingIsFuture(submitCheck.date) ? (
            <div className="meeting-preflight-future">
              <WarningCircle size={16} />
              <p>
                会议计划在 {submitCheck.date} 召开，会议尚未召开，实际召开日期和纪要在会前不能补录。
              </p>
            </div>
          ) : (
            <p className="meeting-preflight-intro">
              当前记录还有以下待补事项，补齐后才能提交审核：
            </p>
          )}
          <ul className="meeting-preflight-list">
            {submitCheck.missing.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
          <div className="inline-note">
            学习要点、讨论共识、工作要求只从原始记录的标签行提取；系统不会自动生成会议纪要、参会人员或组织结论。
          </div>
          <div className="modal-actions">
            <button
              type="button"
              className="button secondary"
              onClick={() => setSubmitCheck(null)}
            >
              取消
            </button>
            <button
              type="button"
              className="button secondary"
              onClick={() => {
                setSubmitCheck(null);
                setDocTab("记录");
              }}
            >
              查看原始记录
            </button>
            {canEdit && ["待召开", "已退回"].includes(submitCheck.status) && (
              <button
                type="button"
                className="button primary"
                onClick={() => {
                  setSubmitCheck(null);
                  openEditor(submitCheck);
                }}
              >
                编辑会议记录
              </button>
            )}
          </div>
        </Modal>
      )}
      {submitting && (
        <Modal
          title="提交纪要审核"
          onClose={() => !busy && setSubmitting(null)}
        >
          <form onSubmit={submitReview}>
            <h3 className="review-title">{submitting.title}</h3>
            <Field label="提交说明" required>
              <textarea
                name="reason"
                required
                rows={3}
                maxLength={2000}
                placeholder="说明已核对的纪要与参会情况"
              />
            </Field>
            <div className="inline-note">
              提交后由另一位同范围授权人员独立审核，当前提交人不能审核自己的记录。
            </div>
            {error && <ErrorBox error={error} />}
            <div className="modal-actions">
              <button
                className="button secondary"
                type="button"
                disabled={busy}
                onClick={() => setSubmitting(null)}
              >
                取消
              </button>
              <button className="button primary" disabled={busy}>
                {busy ? "提交中…" : "确认提交审核"}
              </button>
            </div>
          </form>
        </Modal>
      )}
      {signinRecord && (
        <MeetingSigninModal
          record={signinRecord}
          onClose={() => setSigninRecord(null)}
        />
      )}
      {archiving && (
        <Modal title="确认会议归档" onClose={() => !busy && setArchiving(null)}>
          <form onSubmit={e => { e.preventDefault(); recordAction("archive", archiving, new FormData(e.currentTarget).get("reason").trim()); }}>
            <h3 className="review-title">{archiving.title}</h3>
            <Field label="归档确认意见" required><textarea name="reason" rows={3} required maxLength={2000} /></Field>
            <div className="inline-note">归档与审核分别办理。归档时核对当前版本、审核状态及本校电子归档效力确认；通过后记录转为只读。</div>
            {error && <ErrorBox error={error} />}
            <div className="modal-actions">
              <button type="button" className="button secondary" disabled={busy} onClick={() => setArchiving(null)}>取消</button>
              <button className="button primary" disabled={busy}>{busy ? "办理中…" : "确认归档"}</button>
            </div>
          </form>
        </Modal>
      )}
      {editing && (
        <Modal
          title={editing.id ? "编辑会议记录" : "新增会议"}
          wide
          onClose={closeEditor}
        >
          <form onSubmit={save}>
            <div className="form-grid">
              {IS_LIVE && (
                <div className="inline-note field full">
                  请从支部名册带入参会人员并逐人确认实际出勤；名册外人员可手动添加。保存原始会议记录后，使用“提取纪要”核对送审内容。
                </div>
              )}
              <Field label="会议主题" required full>
                <input
                  name="title"
                  defaultValue={editing.title}
                  placeholder="请输入会议主题"
                  maxLength={150}
                  required
                />
              </Field>
              <Field label="会议类型">
                <select
                  name="type"
                  disabled={IS_LIVE && !!editing.id}
                  value={editorType}
                  onChange={(event) => setEditorType(event.target.value)}
                >
                  {Object.keys(TYPE_MAP).map((t) => (
                    <option key={t}>{t}</option>
                  ))}
                </select>
              </Field>
              <Field label="所属组织" required>
                <select
                  name="orgId"
                  value={editorOrgId}
                  disabled={IS_LIVE && !!editing.id}
                  onChange={(event) => {
                    setEditorOrgId(event.target.value);
                    if (!editing.id) setParticipantRows([]);
                  }}
                >
                  {orgs.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="召开日期" required>
                <input
                  name="date"
                  type="date"
                  defaultValue={editing.date || defaultMeetingDate()}
                  required
                />
              </Field>
              {IS_LIVE && editing.id && <Field label="实际召开日期">
                <input name="held_on" type="date" defaultValue={editing.held_on || ""}
                  max={new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10)} />
              </Field>}
              <Field label="召开时间" required>
                <input
                  name="time"
                  type="time"
                  defaultValue={editing.time || "14:30"}
                  required
                />
              </Field>
              <Field label="主持人" required>
                <input
                  name="host"
                  defaultValue={editing.host}
                  maxLength={40}
                  required
                />
              </Field>
              <Field label="记录人">
                <input
                  name="recorder"
                  defaultValue={editing.recorder}
                  maxLength={100}
                  placeholder="填写会议记录人"
                />
              </Field>
              <Field label="召开地点" required>
                <input
                  name="location"
                  defaultValue={editing.location}
                  maxLength={200}
                  required
                />
              </Field>
              <div className="field full">
                <span>参会人员</span>
                <MeetingParticipantsEditor
                  value={participantRows}
                  onChange={setParticipantRows}
                  orgId={editorOrgId}
                  activityType={
                    TYPE_MAP[editorType] || "branch_member_meeting"
                  }
                  demoMembers={data.members || []}
                  disabled={busy}
                />
              </div>
              <Field label="会议议题" full>
                <textarea
                  name="agenda"
                  rows={3}
                  defaultValue={editing.agenda}
                  maxLength={3000}
                  placeholder="逐项填写会议议题；学习资料请在下方单独登记"
                />
              </Field>
              <Field label="会议记录" full>
                <textarea
                  name="minutes"
                  disabled={IS_LIVE && !editing.id}
                  rows={3}
                  defaultValue={editing.minutes}
                  maxLength={10000}
                  placeholder="请根据实际会议情况填写"
                />
              </Field>
              <div className="field full">
                <span>现场图片（最多 {MEETING_IMAGE_LIMIT} 张）</span>
                <div className="meeting-image-editor">
                  {imageCount > 0 && (
                    <div className="meeting-image-grid meeting-image-edit-grid">
                      {formImages.map((image) => (
                        <div className="meeting-image-edit-item" key={image.id}>
                          <MeetingImage
                            recordId={editing.id}
                            image={image}
                          />
                          <button
                            type="button"
                            className="meeting-image-remove"
                            onClick={() => removeExistingImage(image)}
                            disabled={busy}
                            aria-label="移除现场图片"
                          >
                            <Trash size={13} />
                          </button>
                          <span className="meeting-image-name">
                            {image.file_name || "现场图片"}
                          </span>
                        </div>
                      ))}
                      {pendingImages.map((item) => (
                        <div className="meeting-image-edit-item" key={item.id}>
                          <div className="meeting-image">
                            <img src={item.preview} alt={item.name} />
                          </div>
                          <button
                            type="button"
                            className="meeting-image-remove"
                            onClick={() => removePendingImage(item.id)}
                            disabled={busy}
                            aria-label="移除待上传图片"
                          >
                            <Trash size={13} />
                          </button>
                          <span className="meeting-image-name">
                            {item.name}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                  <label
                    className={`meeting-image-upload ${
                      imageCount >= MEETING_IMAGE_LIMIT ? "disabled" : ""
                    }`}
                  >
                    <input
                      type="file"
                      multiple
                      accept={MEETING_IMAGE_ACCEPT}
                      onChange={chooseImages}
                      disabled={busy || imageCount >= MEETING_IMAGE_LIMIT}
                    />
                    <Image size={20} />
                    <span>
                      {imageCount >= MEETING_IMAGE_LIMIT
                        ? "已达到图片上限"
                        : "选择现场图片"}
                    </span>
                    <small>JPG、PNG 或 WebP，单张不超过 10 MB</small>
                  </label>
                  <div className="inline-note">
                    现场图片随会议版本留存，仅作会议记录佐证；请勿上传涉密材料。
                  </div>
                  {imageError && (
                    <p className="form-error" role="alert">
                      {imageError}
                    </p>
                  )}
                </div>
              </div>
              {IS_LIVE && editing.id && <div className="inline-note field full">
                原文按“学习要点：”“讨论共识：”“工作要求：”分行记录；组织生活会使用“查摆问题：”“批评意见：”“整改方向：”。提取只保留原文中已明确记载的内容。
              </div>}
            </div>
            {error && <ErrorBox error={error} />}
            <div className="modal-actions">
              <button
                type="button"
                className="button secondary"
                onClick={closeEditor}
              >
                取消
              </button>
              <button className="button primary" disabled={busy}>
                {busy ? "保存中…" : "保存会议"}
              </button>
            </div>
          </form>
        </Modal>
      )}
      {externalOpen && (
        <ExternalUpdatesDialog
          orgs={orgs}
          canManageSources={session.user.role === "school_admin"}
          onClose={() => setExternalOpen(false)}
        />
      )}
      {topicOpen && (
        <TopicSuggestionsDialog
          orgs={orgs}
          session={session}
          onClose={() => setTopicOpen(false)}
          onManualCreate={() => {
            setTopicOpen(false);
            openEditor({});
          }}
          onReviewMaterials={
            canManageExternal
              ? () => {
                  setTopicOpen(false);
                  setExternalOpen(true);
                }
              : undefined
          }
          onCreated={(next) => {
            const normalized = normalizeMeeting(next);
            update("meetings", (prev) =>
              prev.map((item) =>
                item.id === normalized.id ? normalized : item,
              ),
            );
            setSelected(normalized.id);
            setTopicOpen(false);
            notify("已按推荐主题创建会议草稿，请核对后保存");
            load();
          }}
        />
      )}
      {agendaSources && (
        <AgendaSourcesDialog
          record={agendaSources}
          onClose={() => setAgendaSources(null)}
          onGenerated={(next) => {
            const normalized = normalizeMeeting(next);
            update("meetings", (prev) =>
              prev.map((item) =>
                item.id === normalized.id ? normalized : item,
              ),
            );
            setAgendaSources(null);
            notify("会议通知、议题单和记录模板已生成，请核对资料和实际情况");
          }}
        />
      )}
      {agendaEditor && (
        <MeetingAgendaItemsDialog
          record={agendaEditor}
          onClose={() => setAgendaEditor(null)}
          onSaved={(next) => {
            const normalized = normalizeMeeting(next);
            update("meetings", (prev) =>
              prev.map((item) =>
                item.id === normalized.id ? normalized : item,
              ),
            );
            setSelected(normalized.id);
            setAgendaEditor(null);
            setDocTab("议题");
            notify("会议议题条目已保存，议题单已同步更新");
          }}
        />
      )}
      {decisionsEditor && (
        <MeetingDecisionsDialog
          record={decisionsEditor}
          onClose={() => setDecisionsEditor(null)}
          onSaved={(next) => {
            const normalized = normalizeMeeting(next);
            update("meetings", (prev) =>
              prev.map((item) =>
                item.id === normalized.id ? normalized : item,
              ),
            );
            setSelected(normalized.id);
            setDecisionsEditor(null);
            setDocTab("决议");
            notify("决议与表决信息已保存");
          }}
        />
      )}
      {documentSettingsOpen && (
        <MeetingDocumentSettingsDialog
          orgs={orgs}
          onClose={() => setDocumentSettingsOpen(false)}
          onSaved={() => {
            setDocumentSettingsOpen(false);
            notify("学校会议文书设置已保存");
          }}
        />
      )}
      {templateOpen && (
        <MeetingTemplateDialog
          orgs={orgs}
          onClose={() => setTemplateOpen(false)}
          onSaved={(data) => {
            setTemplateOpen(false);
            notify(`会议文书模板已发布，第 ${data.version} 版`);
          }}
        />
      )}
      {rebuildOpen && (
        <Modal
          title="批量重建草稿会议文书"
          wide
          flat
          onClose={() => !rebuildBusy && setRebuildOpen(false)}
        >
          <p className="inline-note">
            仅处理当前草稿状态的会议，不覆盖已提交审核、已审核通过或已归档记录。重建会生成新的修订版本，请逐条核对后再提交。
          </p>
          {rebuildError && <ErrorBox error={rebuildError} />}
          <form onSubmit={rebuildDocuments}>
            <div className="form-grid">
              <Field label="重建方式" full>
                <select name="mode" defaultValue="template_only" disabled={rebuildBusy}>
                  <option value="template_only">
                    仅重建记录模板，保留现有议题和会议通知
                  </option>
                  <option value="full">
                    重建议题、会议通知和记录模板，覆盖当前草稿文书
                  </option>
                </select>
              </Field>
              <Field label="组织范围" full>
                <select name="org_unit_id" defaultValue="" disabled={rebuildBusy}>
                  <option value="">全部授权组织</option>
                  {orgs.map((org) => (
                    <option key={org.id} value={org.id}>
                      {org.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="本次操作说明" full required>
                <input
                  name="reason"
                  required
                  maxLength={2000}
                  disabled={rebuildBusy}
                  placeholder="例如：按新版会议文书模板统一整理历史草稿"
                />
              </Field>
            </div>
            <div className="modal-actions">
              <button
                type="button"
                className="button secondary"
                disabled={rebuildBusy}
                onClick={() => setRebuildOpen(false)}
              >
                取消
              </button>
              <button type="submit" className="button primary" disabled={rebuildBusy}>
                {rebuildBusy ? "正在重建…" : "开始重建"}
              </button>
            </div>
          </form>
        </Modal>
      )}
      {previewImage && (
        <Modal
          title={previewImage.image.file_name || "会议现场图片"}
          wide
          onClose={() => setPreviewImage(null)}
        >
          <div className="meeting-image-preview-wrap">
            <MeetingImage
              recordId={previewImage.recordId}
              image={previewImage.image}
              className="meeting-image-preview"
            />
          </div>
        </Modal>
      )}
    </section>
  );
}
export function Activities() {
  const { data, update, notify } = useStore();
  const { session } = useApp();
  const schoolSupervisor = session.user.role === "school_admin";
  const canManage = hasPermission(session, "meeting.manage");
  const wholeSchool = ["school_admin", "system_admin"].includes(
    session.user.role,
  );
  const departmentOptions = wholeSchool
    ? DEPARTMENTS
    : [session.user.department];
  const creatorOrganizationOptions = wholeSchool
    ? DEPARTMENTS
    : session.user.role === "department_admin"
      ? [session.user.department]
      : [
          organizations.find((o) => o.id === session.user.org_unit_id)?.name ||
            session.user.department,
        ];
  const visibleActivities = data.activities.filter((a) =>
    activityInScope(session.user, a),
  );
  const [tab, setTab] = useState(canManage ? "活动管理" : "活动列表");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [department, setDepartment] = useState("");
  const [adding, setAdding] = useState(false);
  const [detail, setDetail] = useState(null);
  const filtered = visibleActivities.filter(
    (a) =>
      a.title.includes(query) &&
      (!status || a.status === status) &&
      (!department || (a.department || a.organization) === department),
  );
  function create(e) {
    e.preventDefault();
    if (!canManage) {
      notify("当前账号没有发布主题党日的权限", "error");
      return;
    }
    const f = new FormData(e.currentTarget);
    const title = f.get("title").trim();
    if (!title) {
      notify("活动主题不能为空", "error");
      return;
    }
    const createdAt = new Date().toISOString();
    const item = {
      id: crypto.randomUUID(),
      title,
      date: f.get("date"),
      location: f.get("location").trim(),
      organization: f.get("organization"),
      orgId: wholeSchool ? undefined : session.user.org_unit_id,
      department: session.user.department || f.get("organization"),
      description: f.get("description").trim(),
      participants: 0,
      status: "报名中",
      cover: 1,
      tenant_id: session.user.tenant_id || "school-1",
      created_by: session.user.id,
      created_at: createdAt,
    };
    update("activities", (prev) => [item, ...prev]);
    update("tasks", (prev) => [
      {
        id: crypto.randomUUID(),
        kind: "activity_notice",
        title: `新主题党日：${title}`,
        date: item.date.slice(5),
        status: "待查看",
        route: "activities",
        completed: false,
        tenant_id: item.tenant_id,
        org_unit_id: item.orgId || "",
        department: item.department,
        activity_id: item.id,
        created_by: session.user.id,
        created_at: createdAt,
      },
      ...(prev || []),
    ]);
    update("notificationReadBy", {});
    setAdding(false);
    setTab("活动管理");
    setStatus("");
    setDepartment("");
    setQuery("");
    notify("活动已发布，相关人员可在消息通知中查看");
  }
  function enroll(item) {
    if (data.enrollments.includes(item.id)) return;
    update("enrollments", (prev) => [...prev, item.id]);
    update("activities", (prev) =>
      prev.map((a) =>
        a.id === item.id ? { ...a, participants: a.participants + 1 } : a,
      ),
    );
    setDetail((prev) =>
      prev ? { ...prev, participants: prev.participants + 1 } : null,
    );
    notify("报名成功，活动已加入我的活动");
  }
  return (
    <section className="panel workspace-panel">
      <PageHeader
        title="主题党日"
        subtitle="让组织生活有温度，让红色精神有传承"
        action={
          canManage &&
          !schoolSupervisor && (
            <button className="button primary" onClick={() => setAdding(true)}>
              <Plus size={18} />
              发起活动
            </button>
          )
        }
      />
      <Tabs
        items={
          canManage
            ? ["活动管理", "活动签到", "活动统计"]
            : ["活动列表", "活动报名"]
        }
        active={tab}
        onChange={setTab}
      />
      <div className="table-toolbar">
        <SearchInput
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="搜索活动主题"
        />
        <Select
          label="活动状态"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="">全部状态</option>
          {["报名中", "进行中", "已结束"].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </Select>
        <Select
          label="所属学院"
          value={department}
          onChange={(e) => setDepartment(e.target.value)}
        >
          <option value="">全部学院</option>
          {departmentOptions.map((d) => (
            <option key={d}>{d}</option>
          ))}
        </Select>
      </div>
      {tab === "活动统计" ? (
        <div className="activity-stats">
          <div>
            <Flag size={30} />
            <strong>{visibleActivities.length}</strong>
            <p>活动总数</p>
          </div>
          <div>
            <UsersThree size={30} />
            <strong>
              {visibleActivities.reduce((n, a) => n + a.participants, 0)}
            </strong>
            <p>累计参与人次</p>
          </div>
          <div>
            <CheckCircle size={30} />
            <strong>
              {
                visibleActivities.filter((a) => data.enrollments.includes(a.id))
                  .length
              }
            </strong>
            <p>我的报名</p>
          </div>
        </div>
      ) : (
        <div className="activity-list">
          {filtered.map((a) => (
            <div className="activity-row" key={a.id}>
              <button
                className="activity-image"
                onClick={() => setDetail(a)}
                aria-label={`查看${a.title}`}
              >
                <img
                  src={`/assets/activity-${a.cover}.png`}
                  alt="主题党日活动现场"
                />
              </button>
              <button className="activity-info" onClick={() => setDetail(a)}>
                <h3>{a.title}</h3>
                <p>
                  <CalendarBlank size={14} />
                  {a.date}
                  <span>·</span>
                  {a.organization}
                </p>
                <span className="activity-location">
                  <MapPin size={13} />
                  {a.location}
                </span>
              </button>
              <div className="activity-enroll">
                <span>
                  参与 <b>{a.participants}</b> 人
                </span>
                <Badge>{a.status}</Badge>
                {["活动签到", "活动报名"].includes(tab) &&
                  !schoolSupervisor && (
                  <button
                    className="text-button link"
                    onClick={() => enroll(a)}
                    disabled={
                      a.status === "已结束" || data.enrollments.includes(a.id)
                    }
                  >
                    {data.enrollments.includes(a.id) ? "已报名" : "报名参与"}
                  </button>
                )}
              </div>
              <button
                className="icon-button"
                onClick={() => setDetail(a)}
                aria-label="查看活动详情"
              >
                <ArrowRight size={18} />
              </button>
            </div>
          ))}
          {!filtered.length && <Empty />}
        </div>
      )}
      <div className="page-note">报名记录保存在当前浏览器，请按组织要求确认参会安排。</div>
      {adding && (
        <Modal title="发起主题党日活动" wide onClose={() => setAdding(false)}>
          <form onSubmit={create}>
            <div className="form-grid">
              <Field label="活动主题" required full>
                <input
                  name="title"
                  required
                  maxLength={120}
                  placeholder="为活动起一个名字"
                />
              </Field>
              <Field label="活动日期" required>
                <input
                  name="date"
                  type="date"
                  defaultValue="2026-10-28"
                  required
                />
              </Field>
              <Field label="组织单位">
                <select name="organization">
                  {creatorOrganizationOptions.map((d) => (
                    <option key={d}>{d}</option>
                  ))}
                </select>
              </Field>
              <Field label="活动地点" required full>
                <input
                  name="location"
                  required
                  maxLength={100}
                  placeholder="请输入活动地点"
                />
              </Field>
              <Field label="活动内容" full>
                <textarea
                  name="description"
                  rows={4}
                  maxLength={2000}
                  placeholder="介绍活动目的、安排和参与要求"
                />
              </Field>
            </div>
            <div className="modal-actions">
              <button
                type="button"
                className="button secondary"
                onClick={() => setAdding(false)}
              >
                取消
              </button>
              <button className="button primary">发布活动</button>
            </div>
          </form>
        </Modal>
      )}
      {detail && (
        <Modal title="活动详情" wide onClose={() => setDetail(null)}>
          <img
            className="activity-detail-image"
            src={`/assets/activity-${detail.cover}.png`}
            alt="主题党日活动现场"
          />
          <h2 className="activity-detail-title">{detail.title}</h2>
          <div className="detail-meta">
            <span>
              <CalendarBlank size={15} />
              {detail.date}
            </span>
            <span>
              <MapPin size={15} />
              {detail.location}
            </span>
            <Badge>{detail.status}</Badge>
          </div>
          <p className="body-copy">{detail.description}</p>
          <div className="modal-actions">
            <span>{detail.participants} 人参与</span>
            {!schoolSupervisor && (
              <button
                className="button primary"
                disabled={
                  detail.status === "已结束" ||
                  data.enrollments.includes(detail.id)
                }
                onClick={() => enroll(detail)}
              >
                {data.enrollments.includes(detail.id)
                  ? "已报名"
                  : detail.status === "已结束"
                    ? "活动已结束"
                    : "报名参与"}
              </button>
            )}
          </div>
        </Modal>
      )}
    </section>
  );
}
export function Learning() {
  const { data, update, notify } = useStore();
  const { session } = useApp();
  const canManage = canManageCourses(session);
  const [tab, setTab] = useState(IS_LIVE ? "学习计划" : "学习课程");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [course, setCourse] = useState(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState(null);
  const [adding, setAdding] = useState(false);
  const [formError, setFormError] = useState(null);
  const [plans, setPlans] = useState([]);
  useEffect(() => {
    if (IS_LIVE)
      request("/study/plans?year=2026")
        .then((res) => setPlans(res.items || res.plans || []))
        .catch(setError);
  }, []);
  const createdCourses = visibleDemoCourses(
    data.courseOfferings || [],
    session,
    canManage,
  );
  const allCourses = [...createdCourses, ...courses];
  const scopeOptions = canManage ? courseScopeOptions(session) : [];
  const filtered = allCourses.filter(
    (c) => c.title.includes(query) && (!category || c.category === category),
  );
  const coursePoints = (id) =>
    allCourses.find((item) => String(item.id) === String(id))?.points ?? 10;
  const completedPoints = Object.entries(data.learning)
    .filter(([, record]) => record.completed)
    .reduce(
      (total, [id, record]) =>
        total + (record.points ?? coursePoints(id)),
      0,
    );
  const filteredPlans = plans.filter(p => (p.title || p.topic || "").includes(query));
  function open(c) {
    setCourse(c);
    setNote(data.learning[c.id]?.note || "");
  }
  function saveNote(complete) {
    update("learning", (prev) => ({
      ...prev,
      [course.id]: {
        ...prev[course.id],
        note,
        completed: complete || prev[course.id]?.completed,
        points: course.points ?? 10,
        date: "2026-10-23",
        title: course.title,
      },
    }));
    notify(complete ? "本次学习已完成，学习记录已更新" : "学习笔记已保存");
    if (complete) setCourse(null);
  }
  function persistCourse(publish, form) {
    if (!form?.reportValidity()) return;
    const values = new FormData(form);
    try {
      const created = createDemoCourse(
        {
          title: values.get("title"),
          subtitle: values.get("subtitle"),
          category: values.get("category"),
          minutes: values.get("minutes"),
          points: values.get("points"),
          cover: values.get("cover"),
          content: values.get("content"),
          orgScope: values.get("orgScope"),
        },
        session,
        publish,
      );
      update("courseOfferings", (prev) => [created, ...(prev || [])]);
      setAdding(false);
      setFormError(null);
      notify(
        publish
          ? "课程已发布，党员和申请人现在可以查看"
          : "课程草稿已保存，发布后党员和申请人可以查看",
      );
    } catch (failure) {
      setFormError(failure);
    }
  }
  function publishCourse(courseToPublish) {
    try {
      const publishedAt = new Date().toISOString();
      const updated = publishDemoCourse(
        data.courseOfferings || [],
        courseToPublish.id,
        session,
        publishedAt,
      );
      update("courseOfferings", updated);
      setCourse({ ...courseToPublish, status: "published", publishedAt });
      notify("课程已发布，党员和申请人现在可以查看");
    } catch (failure) {
      notify(failure.message, "error");
    }
  }
  return (
    <section className="panel workspace-panel">
      <PageHeader
        title="学习教育"
        subtitle="在常学常新中加强理论修养，在真学真信中坚定理想信念"
        action={
          canManage &&
          tab === "学习课程" && (
            <button
              className="button primary"
              onClick={() => {
                setFormError(null);
                setAdding(true);
              }}
            >
              <Plus size={16} />
              编制课程
            </button>
          )
        }
      />
      <Tabs
        items={IS_LIVE ? ["学习计划"] : ["学习课程", "学习计划", "学习情况", "在线考试", "学习积分"]}
        active={tab}
        onChange={setTab}
      />
      {error && <ErrorBox error={error} />}
      <div className="table-toolbar">
        <SearchInput
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={IS_LIVE ? "搜索已加载学习计划" : "请输入课程名称"}
        />
        {!IS_LIVE && <Select
          label="课程类型"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
        >
          <option value="">全部类型</option>
          {["理论学习", "党史学习", "业务培训", "党性教育"].map((t) => (
            <option key={t}>{t}</option>
          ))}
        </Select>}
        <span className="toolbar-spacer" />
        <span className="muted small-text">
          {IS_LIVE
            ? "中心组学习计划"
            : `共 ${allCourses.length} 门学习课程`}
        </span>
      </div>
      {IS_LIVE ? (
        <div className="learning-live-list">
          {filteredPlans.map((p) => (
            <div className="learning-plan" key={p.id}>
              <BookOpen size={28} />
              <div>
                <h3>{p.title || p.topic || "中心组学习计划"}</h3>
                <p>
                  {p.year} · {p.status || "已登记"}
                </p>
              </div>
            </div>
          ))}
          {!filteredPlans.length && (
            <Empty
              title={query ? "暂无匹配的学习计划" : "暂无授权学习计划"}
              description={query ? "请调整计划名称后重试。" : "请先在年度学习计划中编制学习安排。"}
            />
          )}
        </div>
      ) : tab === "学习课程" ? (
        <div className="course-grid">
          {filtered.map((c) => (
            <button className="course-card" key={c.id} onClick={() => open(c)}>
              <div className="course-cover">
                <img src={`/assets/course-${c.cover}.png`} alt={c.title} />
                <span className="course-category">{c.category}</span>
                <span className="course-play">
                  <BookOpen size={18} weight="fill" />
                </span>
                {data.learning[c.id]?.completed && (
                  <span className="course-complete">
                    <CheckCircle size={14} weight="fill" />
                    已学完
                  </span>
                )}
              </div>
              <h3>{c.title}</h3>
              <p>{c.subtitle}</p>
              <div className="course-meta">
                <span>
                  <Clock size={12} />
                  {c.minutes}分钟
                </span>
                <span>
                  {c.status === "draft"
                    ? "草稿待发布"
                    : `${c.students}人学习`}
                </span>
              </div>
            </button>
          ))}
          {!filtered.length && <Empty />}
        </div>
      ) : tab === "学习计划" ? (
        <div className="learning-plan-list">
          {courses.slice(0, 3).map((c, i) => (
            <div className="learning-plan" key={c.id}>
              <div className="learning-plan-index">0{i + 1}</div>
              <div>
                <h3>{c.title}</h3>
                <p>2026年10月学习计划 · 理论学习与交流研讨</p>
              </div>
              <Badge>
                {data.learning[c.id]?.completed ? "已完成" : "进行中"}
              </Badge>
              <button className="button secondary" onClick={() => open(c)}>
                开始学习
              </button>
            </div>
          ))}
        </div>
      ) : tab === "学习情况" || tab === "学习积分" ? (
        <div className="learning-records">
          <div className="mini-stat-grid">
            <div>
              <p>已完成专题</p>
              <strong>
                {Object.values(data.learning).filter((l) => l.completed).length}
              </strong>
            </div>
            <div>
              <p>已保存笔记</p>
              <strong>
                {Object.values(data.learning).filter((l) => l.note).length}
              </strong>
            </div>
            <div>
              <p>学习积分</p>
              <strong>{completedPoints}</strong>
            </div>
          </div>
          {Object.entries(data.learning).map(([id, l]) => (
            <div className="learning-plan" key={id}>
              <BookOpen size={25} />
              <div>
                <h3>{l.title}</h3>
                <p>
                  {l.date} · {l.note ? "已记录学习笔记" : "暂无笔记"}
                </p>
              </div>
              <Badge>{l.completed ? "已完成" : "进行中"}</Badge>
              <button
                className="text-button link"
                onClick={() => open(allCourses.find((c) => String(c.id) === id))}
              >
                继续学习
              </button>
            </div>
          ))}
          {!Object.keys(data.learning).length && (
            <Empty
              title="从第一门专题开始"
              description="学习并保存笔记后，可在这里回顾学习记录。"
            />
          )}
        </div>
      ) : (
        <div className="organization-guidance">
          <BookOpen size={43} weight="duotone" />
          <h3>考试安排待发布</h3>
          <p>
            在线测评暂不可用，请按学校发布的考试安排参加学习测评。
          </p>
        </div>
      )}
      <div className="page-note">
        {!IS_LIVE && "当前提供专题阅读和学习笔记，视频资源暂不可用。"}
      </div>
      {course && (
        <Modal title="专题学习" wide onClose={() => setCourse(null)}>
          <div className="course-study-hero">
            <img
              src={`/assets/course-${course.cover}.png`}
              alt={course.title}
            />
            <div>
              <div className="badge-row">
                <Badge tone="red">{course.category}</Badge>
                {course.status === "draft" && (
                  <Badge tone="orange">草稿</Badge>
                )}
              </div>
              <h2>{course.title}</h2>
              <p>{course.subtitle}</p>
              {course.orgName && (
                <p className="muted small-text">
                  组织范围：{course.orgName}
                </p>
              )}
            </div>
          </div>
          <div className="reading-material">
            <h3>学习导读</h3>
            <p>{course.content}</p>
            <div className="inline-note">
              学习内容以学校发布的课程资源和现行制度为准。完成学习可获得
              {course.points ?? 10} 积分。
            </div>
          </div>
          {course.status === "draft" ? (
            <>
              <div className="inline-note">
                课程尚未发布。发布后党员和申请人可以查看，草稿仅课程管理人员可见。
              </div>
              <div className="modal-actions">
                <button
                  className="button secondary"
                  onClick={() => setCourse(null)}
                >
                  关闭
                </button>
                {canManageOffering(course, session) && (
                  <button
                    className="button primary"
                    onClick={() => publishCourse(course)}
                  >
                    <CheckCircle size={17} />
                    确认发布
                  </button>
                )}
              </div>
            </>
          ) : (
            <>
              <Field label="我的学习笔记">
                <textarea
                  rows={5}
                  maxLength={5000}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="记录学习收获、思考与行动计划…"
                />
              </Field>
              <div className="modal-actions">
                <button
                  className="button secondary"
                  onClick={() => saveNote(false)}
                >
                  保存笔记
                </button>
                <button
                  className="button primary"
                  onClick={() => saveNote(true)}
                >
                  <CheckCircle size={17} />
                  完成本次学习
                </button>
              </div>
            </>
          )}
        </Modal>
      )}
      {adding && (
        <Modal
          title="编制课程"
          wide
          onClose={() => {
            setAdding(false);
            setFormError(null);
          }}
        >
          <form
            onSubmit={(event) => {
              event.preventDefault();
              persistCourse(false, event.currentTarget);
            }}
          >
            {formError && <ErrorBox error={formError} />}
            <div className="form-grid">
              <Field label="课程名称" required full>
                <input
                  name="title"
                  required
                  maxLength={120}
                  placeholder="请输入课程名称"
                />
              </Field>
              <Field label="组织范围" required>
                <select
                  name="orgScope"
                  required
                  defaultValue={scopeOptions[0]?.value || ""}
                >
                  {scopeOptions.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="课程类型" required>
                <select name="category" defaultValue="理论学习">
                  {["理论学习", "党史学习", "业务培训", "党性教育"].map(
                    (type) => (
                      <option key={type}>{type}</option>
                    ),
                  )}
                </select>
              </Field>
              <Field label="课程简介" full>
                <input
                  name="subtitle"
                  maxLength={120}
                  placeholder="简要说明课程主题"
                />
              </Field>
              <Field label="学习时长（分钟）" required>
                <input
                  name="minutes"
                  type="number"
                  min="1"
                  max="10000"
                  defaultValue="30"
                  required
                />
              </Field>
              <Field label="完成积分" required>
                <input
                  name="points"
                  type="number"
                  min="0"
                  max="1000"
                  defaultValue="10"
                  required
                />
              </Field>
              <Field label="课程封面">
                <select name="cover" defaultValue="1">
                  {Array.from({ length: 8 }, (_, index) => (
                    <option key={index + 1} value={index + 1}>
                      封面 {index + 1}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="学习内容" required full>
                <textarea
                  name="content"
                  rows={6}
                  required
                  maxLength={5000}
                  placeholder="填写课程导读、学习材料和思考要求"
                />
              </Field>
            </div>
            <div className="modal-actions">
              <button
                type="button"
                className="button secondary"
                onClick={() => {
                  setAdding(false);
                  setFormError(null);
                }}
              >
                取消
              </button>
              <button className="button secondary">保存草稿</button>
              <button
                type="button"
                className="button primary"
                onClick={(event) =>
                  persistCourse(true, event.currentTarget.form)
                }
              >
                保存并发布
              </button>
            </div>
          </form>
        </Modal>
      )}
    </section>
  );
}

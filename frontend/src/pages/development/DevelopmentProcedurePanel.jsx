import {
  FileText,
  CheckCircle,
  ClipboardText,
  UserCircle,
  IdentificationCard,
  Clock,
  ShieldCheck,
} from "@phosphor-icons/react";
import { Badge } from "../../components";
import { VOTE_MEETING_LABELS, procedureStatusLabel, procedureTone } from "./model";

export function DevelopmentProcedurePanel({
  state,
  stage,
  canRegisterBranch,
  canRegisterUpper,
  disabled,
  onRegister,
}) {
  const contacts = state.contacts || {};
  const introducers = state.introducers || {};
  const branch = state.branch_committee_review || {};
  const preReview = state.upper_pre_review || {};
  const form = state.application_form || {};
  const publicity = state.publicity || {};
  const talk = state.upper_talk || {};
  const branchVote = state.branch_vote || {};
  const outcome = state.probation_outcome || {};
  const higherRecord = state.higher_record || {};
  const partyGroup = state.party_group || {};
  const secondaryReview = state.secondary_review || {};
  const introducerItems = Array.isArray(introducers.current)
    ? introducers.current
    : [];
  return (
    <>
      <div className="inline-note">
        {state.requirement ||
          "接收预备党员前应完成培养联系人、2名不同入党介绍人、支委会审查、上级党委预审和入党志愿书登记；公示应登记起止日期并按5个工作日核对。上级党委派人谈话应在上级审批前完成；二级党组织审议与专职组织员签字按学校节点单独登记。系统只登记事实，不替代组织程序。"}
      </div>
      <div className="procedure-grid">
        <div className="development-gate-card">
          <span className="metric-icon blue">
            <UserCircle size={22} />
          </span>
          <div>
            <h3>
              培养联系人{" "}
              <Badge tone={contacts.satisfied ? "green" : "blue"}>
                {contacts.satisfied ? "已登记" : "未登记"}
              </Badge>
            </h3>
            <p>{contacts.notice || "尚未登记培养联系人"}</p>
            {contacts.current && (
              <p>
                {contacts.current.details?.linked_name ||
                  contacts.current.details?.external_name ||
                  "未填写姓名"}
                （
                {contacts.current.details?.linked_org ||
                  contacts.current.details?.external_org ||
                  "未填写组织"}
                ）；指定日期：{contacts.current.occurred_on || "未登记"}
                {contacts.current.details?.external
                  ? "；外部正式党员（已人工核验）"
                  : "；档案内正式党员"}
              </p>
            )}
            <p>
              培养联系人由党支部指定，优先关联本校正式党员档案；外部正式党员须人工核验并留下依据。
            </p>
          </div>
          {canRegisterBranch && (
            <button
              type="button"
              className="button secondary"
              disabled={disabled}
              onClick={() => onRegister("contact")}
            >
              {contacts.current ? "登记新联系人" : "登记培养联系人"}
            </button>
          )}
        </div>

        <div className="development-gate-card">
          <span className="metric-icon blue">
            <IdentificationCard size={22} />
          </span>
          <div>
            <h3>
              入党介绍人{" "}
              <Badge tone={introducers.satisfied ? "green" : "blue"}>
                {introducers.count
                  ? `已登记 ${introducers.count} 名`
                  : "未登记"}
              </Badge>
            </h3>
            <p>{introducers.notice || "尚未登记入党介绍人"}</p>
            {introducerItems.map((item) => (
              <p key={item.id}>
                {item.title || "入党介绍人"}：
                {item.details?.linked_name ||
                  item.details?.external_name ||
                  "未填写姓名"}
                （
                {item.details?.linked_org ||
                  item.details?.external_org ||
                  "未填写组织"}
                ）；确定日期：{item.occurred_on || "未登记"}
                {item.details?.external
                  ? "；外部正式党员（已人工核验）"
                  : ""}
              </p>
            ))}
            <p>
              接收预备党员前须登记2名入党介绍人；优先关联本校正式党员档案，外部正式党员须人工核验。
            </p>
          </div>
          {canRegisterBranch && (
            <button
              type="button"
              className="button secondary"
              disabled={disabled}
              onClick={() => onRegister("introducer")}
            >
              登记入党介绍人
            </button>
          )}
        </div>

        <div className="development-gate-card">
          <span className="metric-icon blue">
            <Clock size={22} />
          </span>
          <div>
            <h3>
              公示{" "}
              <Badge tone={procedureTone(publicity)}>
                {procedureStatusLabel(publicity)}
              </Badge>
            </h3>
            <p>{publicity.notice || "尚未登记公示起止日期"}</p>
            {publicity.current && (
              <p>
                公示期：{publicity.current.details?.start_on || "未登记"} 至{" "}
                {publicity.current.details?.end_on || "未登记"}；工作日：
                {publicity.current.details?.working_days || "未登记"}
              </p>
            )}
            <p>
              细则要求公示5个工作日；系统按周一至周五核算，法定节假日和公示原件仍由人工核对。
            </p>
          </div>
          {canRegisterBranch && (
            <button
              type="button"
              className="button secondary"
              disabled={disabled}
              onClick={() => onRegister("publicity")}
            >
              登记公示
            </button>
          )}
        </div>

        <div className="development-gate-card">
          <span className="metric-icon blue">
            <ClipboardText size={22} />
          </span>
          <div>
            <h3>
              支委会审查{" "}
              <Badge tone={procedureTone(branch)}>
                {procedureStatusLabel(branch)}
              </Badge>
            </h3>
            <p>{branch.notice || "尚未登记支委会审查"}</p>
            {branch.current && (
              <p>
                审查日期：{branch.current.occurred_on || "未登记"}；审查意见：
                {branch.current.summary || "未填写"}；参加人员：
                {branch.current.details?.attendees || "未登记"}
              </p>
            )}
            <p>
              支委会审查由支部委员会形成意见，系统只登记审查结论，不代替支委会研究。
            </p>
          </div>
          {canRegisterBranch && (
            <button
              type="button"
              className="button secondary"
              disabled={disabled}
              onClick={() => onRegister("branch_committee_review")}
            >
              登记支委会审查
            </button>
          )}
        </div>

        <div className="development-gate-card">
          <span className="metric-icon blue">
            <ShieldCheck size={22} />
          </span>
          <div>
            <h3>
              上级党委预审{" "}
              <Badge tone={procedureTone(preReview)}>
                {procedureStatusLabel(preReview)}
              </Badge>
            </h3>
            <p>{preReview.notice || "尚未登记上级党委预审"}</p>
            {preReview.current && (
              <p>
                报送日期：{preReview.current.details?.submitted_on || "未登记"}；
                预审日期：{preReview.current.occurred_on || "未登记"}；上级党组织：
                {preReview.current.details?.upper_org || "未登记"}；批复文号：
                {preReview.current.details?.reply_no || "未登记"}；预审意见：
                {preReview.current.summary || "未填写"}
              </p>
            )}
            <p>
              上级党委预审由上级党组织办理；系统只登记预审事实和批复要素，不替代上级审批。
            </p>
          </div>
          {canRegisterUpper && (
            <button
              type="button"
              className="button secondary"
              disabled={disabled}
              onClick={() => onRegister("upper_pre_review")}
            >
              登记预审结果
            </button>
          )}
        </div>

        <div className="development-gate-card">
          <span className="metric-icon blue">
            <FileText size={22} />
          </span>
          <div>
            <h3>
              入党志愿书{" "}
              <Badge tone={procedureTone(form)}>
                {procedureStatusLabel(form)}
              </Badge>
            </h3>
            <p>{form.notice || "尚未登记入党志愿书"}</p>
            {form.current && (
              <p>
                填写日期：{form.current.occurred_on || "未登记"}；志愿书编号：
                {form.current.details?.form_no || "未登记"}；审核日期：
                {form.current.details?.reviewed_on || "未登记"}；19项核对：
                {form.current.details?.checklist?.length || 0}/19
              </p>
            )}
            <p>
              志愿书编号、填写和审核状态按原件登记；支部大会决议仍单独归档，不因登记志愿书自动形成决议。
            </p>
          </div>
          {canRegisterBranch && (
            <button
              type="button"
              className="button secondary"
              disabled={disabled}
              onClick={() => onRegister("application_form")}
            >
              登记入党志愿书
            </button>
          )}
        </div>

        <div className="development-gate-card">
          <span className="metric-icon blue">
            <Clock size={22} />
          </span>
          <div>
            <h3>
              上级党委派人谈话{" "}
              <Badge tone={procedureTone(talk)}>
                {procedureStatusLabel(talk)}
              </Badge>
            </h3>
            <p>{talk.notice || "尚未登记上级党委派人谈话"}</p>
            {talk.current && (
              <p>
                谈话日期：{talk.current.occurred_on || "未登记"}；谈话人：
                {talk.current.details?.talker || "未登记"}；谈话情况：
                {talk.current.summary || "未填写"}
              </p>
            )}
            <p>
              上级党委派人谈话应在上级审批前完成；系统只登记谈话事实，不替代上级审批。
            </p>
          </div>
          {canRegisterUpper && (
            <button
              type="button"
              className="button secondary"
              disabled={disabled}
              onClick={() => onRegister("upper_talk")}
            >
              登记谈话记录
            </button>
          )}
        </div>
      </div>

      {["发展对象", "预备党员", "正式党员"].includes(stage) && (
        <>
          <div className="sub-toolbar">
            <span>支部大会票决与预备党员转正</span>
          </div>
          <div className="procedure-grid">
            <div className="development-gate-card">
              <span className="metric-icon blue">
                <ClipboardText size={22} />
              </span>
              <div>
                <h3>
                  支部大会票决{" "}
                  <Badge tone={procedureTone(branchVote)}>
                    {procedureStatusLabel(branchVote)}
                  </Badge>
                </h3>
                <p>{branchVote.notice || "尚未登记支部大会票决"}</p>
                {branchVote.current && (
                  <p>
                    票决事项：
                    {VOTE_MEETING_LABELS[
                      branchVote.current.details?.meeting_for
                    ] || "支部大会"}
                    ；票决日期：{branchVote.current.occurred_on || "未登记"}；
                    应到/实到：
                    {branchVote.current.details?.eligible_count ?? "—"}/
                    {branchVote.current.details?.attended_count ?? "—"}；
                    同意/不同意/弃权：
                    {branchVote.current.details?.agree_count ?? "—"}/
                    {branchVote.current.details?.disagree_count ?? "—"}/
                    {branchVote.current.details?.abstain_count ?? "—"}；
                    决议：{branchVote.current.summary || "未填写"}
                  </p>
                )}
                <p>
                  票决结果由组织人员按会议记录登记，系统不按票数自动判定通过。
                </p>
              </div>
              {canRegisterBranch && (
                <button
                  type="button"
                  className="button secondary"
                  disabled={disabled}
                  onClick={() => onRegister("branch_vote")}
                >
                  {stage === "发展对象" ? "登记接收票决" : "登记支部大会票决"}
                </button>
              )}
            </div>

            {["预备党员", "正式党员"].includes(stage) && (
              <div className="development-gate-card">
                <span className="metric-icon blue">
                  <ShieldCheck size={22} />
                </span>
                <div>
                  <h3>
                    预备党员转正结果{" "}
                    <Badge tone={procedureTone(outcome)}>
                      {procedureStatusLabel(outcome)}
                    </Badge>
                  </h3>
                  <p>{outcome.notice || "尚未登记预备党员转正结果"}</p>
                  {outcome.current && (
                    <p>
                      决定日期：{outcome.current.occurred_on || "未登记"}；
                      结论：{outcome.current.summary || "未填写"}
                      {outcome.current.details?.reason_label
                        ? `；情形：${outcome.current.details.reason_label}`
                        : ""}
                      {outcome.current.details?.effective_until
                        ? `；延长至 ${outcome.current.details.effective_until}`
                        : ""}
                    </p>
                  )}
                  <p>
                    按期转正、延长预备期和取消预备党员资格均按组织结论登记；延长预备期不是新阶段。
                  </p>
                </div>
                {canRegisterBranch && (
                  <button
                    type="button"
                    className="button secondary"
                    disabled={disabled}
                    onClick={() => onRegister("probation_outcome")}
                  >
                    登记转正结果
                  </button>
                )}
              </div>
            )}
          </div>
        </>
      )}

      {["预备党员", "正式党员"].includes(stage) && (
        <>
          <div className="sub-toolbar">
            <span>预备党员后续事项</span>
          </div>
          <div className="procedure-grid">
            <div className="development-gate-card">
              <span className="metric-icon blue">
                <FileText size={22} />
              </span>
              <div>
                <h3>
                  再上一级党委组织部门备案{" "}
                  <Badge tone={procedureTone(higherRecord)}>
                    {procedureStatusLabel(higherRecord)}
                  </Badge>
                </h3>
                <p>
                  {higherRecord.notice ||
                    "尚未登记再上一级党委组织部门备案"}
                </p>
                {higherRecord.current && (
                  <p>
                    备案日期：{higherRecord.current.occurred_on || "未登记"}；
                    上级党组织：{higherRecord.current.details?.upper_org || "未登记"}；
                    批复文号：{higherRecord.current.details?.reply_no || "未登记"}
                  </p>
                )}
                <p>
                  仅登记备案事实和批复要素，不代替再上一级党委组织部门办理。
                </p>
              </div>
              {canRegisterUpper && (
                <button
                  type="button"
                  className="button secondary"
                  disabled={disabled}
                  onClick={() => onRegister("higher_record")}
                >
                  登记备案
                </button>
              )}
            </div>

            <div className="development-gate-card">
              <span className="metric-icon blue">
                <UserCircle size={22} />
              </span>
              <div>
                <h3>
                  编入党支部和党小组{" "}
                  <Badge tone={procedureTone(partyGroup)}>
                    {procedureStatusLabel(partyGroup)}
                  </Badge>
                </h3>
                <p>
                  {partyGroup.notice || "尚未登记编入党支部和党小组"}
                </p>
                {partyGroup.current && (
                  <p>
                    编入日期：{partyGroup.current.occurred_on || "未登记"}；
                    党支部：{partyGroup.current.details?.party_branch || "未登记"}；
                    党小组：{partyGroup.current.details?.party_group || "未登记"}
                  </p>
                )}
                <p>
                  编入党支部和党小组由支部办理；系统只做轻量登记，不建立独立模块。
                </p>
              </div>
              {canRegisterBranch && (
                <button
                  type="button"
                  className="button secondary"
                  disabled={disabled}
                  onClick={() => onRegister("party_group")}
                >
                  登记编组
                </button>
              )}
            </div>

            <div className="development-gate-card">
              <span className="metric-icon blue">
                <ShieldCheck size={22} />
              </span>
              <div>
                <h3>
                  二级党组织审议{" "}
                  <Badge tone={secondaryReview.satisfied ? "green" : "blue"}>
                    {secondaryReview.satisfied ? "已登记" : "待登记"}
                  </Badge>
                </h3>
                <p>{secondaryReview.notice || "尚未登记二级党组织审议与组织员签字"}</p>
                {secondaryReview.current && (
                  <p>
                    节点：{secondaryReview.current.details?.node_label || "未登记"}；
                    会议日期：
                    {secondaryReview.current.details?.meeting_on ||
                      secondaryReview.current.occurred_on ||
                      "未登记"}
                    ；组织员：
                    {secondaryReview.current.details?.organizer_name || "未登记"}；
                    签字日期：
                    {secondaryReview.current.details?.signed_on || "未登记"}
                  </p>
                )}
                <p>
                  按学校节点登记二级党组织会议审议和专职组织员审核签字；系统只登记事实，不替代会议和签字。
                </p>
              </div>
              {canRegisterUpper && (
                <button
                  type="button"
                  className="button secondary"
                  disabled={disabled}
                  onClick={() => onRegister("secondary_review")}
                >
                  登记二级审议
                </button>
              )}
            </div>

            {stage === "预备党员" && (
              <div className="development-gate-card">
                <span className="metric-icon blue">
                  <CheckCircle size={22} />
                </span>
                <div>
                  <h3>
                    入党宣誓 <Badge tone="orange">待组织</Badge>
                  </h3>
                  <p>
                    入党宣誓由党组织安排，系统只做提醒，不建立独立宣誓模块。
                  </p>
                  <p>
                    宣誓完成后，请在“流程看板”中由具备阶段办理权限的人员标记已宣誓。
                  </p>
                </div>
              </div>
            )}
          </div>
        </>
      )}
    </>
  );
}

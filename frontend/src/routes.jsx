import { lazy } from "react";
import { hasPermission, isSelfService } from "./roles";
import { RoleHome } from "./pages/RoleHome";
import { AccountSettings } from "./pages/AccountSettings";

const lazyNamed = (loader, name) =>
  lazy(() => loader().then((module) => ({ default: module[name] })));

const loadSchoolWorkspace = () => import("./pages/SchoolWorkspace");
const SchoolDashboard = lazyNamed(loadSchoolWorkspace, "SchoolDashboard");
const SchoolRecordsPage = lazyNamed(loadSchoolWorkspace, "SchoolRecordsPage");
const SchoolDevelopment = lazyNamed(loadSchoolWorkspace, "SchoolDevelopment");
const SchoolStatistics = lazyNamed(loadSchoolWorkspace, "SchoolStatistics");
const SchoolNotices = lazyNamed(loadSchoolWorkspace, "SchoolNotices");
const SchoolManagement = lazyNamed(loadSchoolWorkspace, "SchoolManagement");

const PlatformHome = lazyNamed(() => import("./pages/PlatformHome"), "PlatformHome");
const PlatformOperations = lazyNamed(() => import("./pages/PlatformOperations"), "PlatformOperations");
const PlatformConfiguration = lazyNamed(() => import("./pages/PlatformOperations"), "PlatformConfiguration");
const PlatformTenants = lazyNamed(() => import("./pages/PlatformIdentity"), "PlatformTenants");
const PlatformAccounts = lazyNamed(() => import("./pages/PlatformIdentity"), "PlatformAccounts");
const PlatformAudit = lazyNamed(() => import("./pages/PlatformIdentity"), "PlatformAudit");

const loadPersonal = () => import("./pages/Personal");
const PersonalHome = lazyNamed(loadPersonal, "PersonalHome");
const OwnArchive = lazyNamed(loadPersonal, "OwnArchive");
const OwnMaterials = lazyNamed(loadPersonal, "OwnMaterials");

const MaterialInbox = lazyNamed(() => import("./pages/MaterialInbox"), "MaterialInbox");
const ReviewCenter = lazyNamed(() => import("./pages/ReviewCenter"), "ReviewCenter");
const DevelopmentWorkbench = lazyNamed(() => import("./pages/DevelopmentWorkbench"), "DevelopmentWorkbench");
const Notifications = lazyNamed(() => import("./pages/Notifications"), "Notifications");
const Administration = lazyNamed(() => import("./pages/Administration"), "Administration");
const PartyFee = lazyNamed(() => import("./pages/PartyFee"), "PartyFee");

const loadMembers = () => import("./pages/Members");
const Organization = lazyNamed(loadMembers, "Organization");
const Members = lazyNamed(loadMembers, "Members");
const MemberInfoPage = lazyNamed(() => import("./pages/MemberInfo"), "MemberInfoPage");

const loadActivities = () => import("./pages/Activities");
const Meetings = lazyNamed(loadActivities, "Meetings");
const Activities = lazyNamed(loadActivities, "Activities");

const loadWorkspace = () => import("./pages/Workspace");
const Assistant = lazyNamed(loadWorkspace, "Assistant");
const Knowledge = lazyNamed(loadWorkspace, "Knowledge");
const Assessment = lazyNamed(loadWorkspace, "Assessment");
const Settings = lazyNamed(loadWorkspace, "Settings");
const Analytics = lazyNamed(() => import("./pages/Analytics"), "Analytics");

const LiveAssessment = lazyNamed(() => import("./pages/LiveAssessment"), "LiveAssessment");
const LiveLearning = lazyNamed(() => import("./pages/LiveLearningWorkspace"), "LiveLearningWorkspace");
const LivePersonalWorkspace = lazyNamed(() => import("./pages/LiveLearningWorkspace"), "LivePersonalWorkspace");
const LiveSchoolBusiness = lazyNamed(() => import("./pages/LiveSchoolBusiness"), "LiveSchoolBusiness");
const LiveEducation = lazyNamed(() => import("./pages/LiveEducation"), "LiveEducation");
const LiveKnowledge = lazyNamed(() => import("./pages/LiveKnowledge"), "LiveKnowledge");
const LiveBusinessWorkspace = lazyNamed(() => import("./pages/LiveBusinessWorkspace"), "LiveBusinessWorkspace");

/**
 * 页面路由表：新增页面时在 switch 中补一个 case，不再扩展三元链。
 * 权限与“本校暂无业务记录”等页面级守卫仍由 App 负责。
 */
export function RouteView({ route, session, school, isLive, onLogout }) {
  if (route === "dashboard") {
    if (session.user.role === "system_admin") return <PlatformHome />;
    if (isSelfService(session.user))
      return isLive ? (
        <LivePersonalWorkspace>
          <PersonalHome />
        </LivePersonalWorkspace>
      ) : (
        <PersonalHome />
      );
    if (session.user.role === "school_admin") return <SchoolDashboard />;
    return isLive ? (
      <LivePersonalWorkspace>
        <RoleHome />
      </LivePersonalWorkspace>
    ) : (
      <RoleHome />
    );
  }

  if (session.user.role === "system_admin") {
    if (route === "tenants") return <PlatformTenants />;
    if (route === "accounts") return <PlatformAccounts />;
    if (route === "audit") return <PlatformAudit />;
  }

  switch (route) {
    case "operations":
      return <PlatformOperations />;
    case "configuration":
      return <PlatformConfiguration />;
    case "self-archive":
      return <OwnArchive />;
    case "self-materials":
      return <OwnMaterials />;
    case "inbox":
      return <MaterialInbox />;
    case "notifications":
      return <Notifications />;
    case "party-fee":
    case "self-fee":
      // 同一组件按权限切换形态：有台账权限走管理视图，否则只看本人记录
      return <PartyFee />;
    case "reviews":
      return school && !isLive ? <SchoolRecordsPage mode="reviews" /> : <ReviewCenter />;
    case "school-supervision":
      return isLive ? <LiveSchoolBusiness mode="tasks" /> : <SchoolRecordsPage mode="supervision" />;
    case "school-development":
      return isLive ? (
        <LiveBusinessWorkspace>
          <SchoolDevelopment />
        </LiveBusinessWorkspace>
      ) : (
        <SchoolDevelopment />
      );
    case "school-life":
      return isLive ? (
        <LiveBusinessWorkspace kind="life">
          <Meetings />
        </LiveBusinessWorkspace>
      ) : (
        <SchoolRecordsPage mode="life" />
      );
    case "school-learning":
      return isLive ? <LiveLearning /> : <SchoolRecordsPage mode="learning" />;
    case "school-notices":
      return isLive ? <LiveSchoolBusiness mode="notices" /> : <SchoolNotices />;
    case "school-accounts":
      return <PlatformAccounts />;
    case "school-permissions":
    case "school-rules":
      return isLive ? (
        <LiveSchoolBusiness mode={route.slice(7)} />
      ) : (
        <SchoolManagement mode={route.slice(7)} />
      );
    case "accounts":
    case "tenants":
    case "audit":
      return <Administration section={route} />;
    case "development":
      return isLive ? (
        <LiveBusinessWorkspace>
          <DevelopmentWorkbench />
        </LiveBusinessWorkspace>
      ) : (
        <DevelopmentWorkbench />
      );
    case "assistant":
      return <Assistant />;
    case "organization":
      return <Organization />;
    case "members":
    case "archive":
      return <Members mode={route} />;
    case "member-info":
      return <MemberInfoPage />;
    case "meetings":
      return isLive ? (
        <LiveBusinessWorkspace kind="life">
          <Meetings />
        </LiveBusinessWorkspace>
      ) : (
        <Meetings />
      );
    case "activities":
      return isLive ? <LiveEducation eventOnly /> : <Activities />;
    case "learning":
      return isLive && !school && hasPermission(session, "study.query") ? (
        <LiveLearning />
      ) : (
        <LiveEducation />
      );
    case "analytics":
      return school ? <SchoolStatistics /> : <Analytics />;
    case "profile":
      return <AccountSettings onLogout={onLogout} />;
    case "knowledge":
      return isLive ? <LiveKnowledge /> : <Knowledge />;
    case "assessment":
      return isLive ? (
        <LiveAssessment />
      ) : school ? (
        <SchoolRecordsPage mode="assessment" />
      ) : (
        <Assessment />
      );
    case "settings":
      return <Settings />;
    default:
      return null;
  }
}

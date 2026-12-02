// 发展党员时限体检：把后端已经强制的三条时限规则前置到录入环节，
// 录入身份证号 / 出生年月 / 申请书落款 / 决定日期时即时提示，不再等提交后被 422 拦住。
//
// 口径必须与后端一致，改一处改两处：
// - 满 18 周岁：backend/app/rules/member_league.py 的 age_on / add_years
// - 申请满 6 个月：backend/app/rules/member_stages.py 的 TransitionRule.min_months（自然月）
// - 积极分子满 1 年：同文件的 min_days=365（按天，不是自然年）
// 本模块只做提示，不改变保存与流转结果；系统不替组织下结论。

import { addCalendarDays, addCalendarMonths, dateOnly } from "./pages/development/model.js";

const ID_WEIGHTS = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2];
const ID_CHECK_CODES = ["1", "0", "X", "9", "8", "7", "6", "5", "4", "3", "2"];

// 各阶段流转的最短时限，与 DEFAULT_TRANSITIONS 保持一致。
export const MIN_MONTHS_APPLICATION_TO_ACTIVIST = 6;
export const MIN_DAYS_ACTIVIST_TO_CANDIDATE = 365;
export const MIN_AGE_AT_APPLICATION = 18;

function isoToday() {
  const now = new Date();
  const pad = (value) => String(value).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

function validDateText(value) {
  const text = dateOnly(value);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return false;
  const [year, month, day] = text.split("-").map(Number);
  if (month < 1 || month > 12 || day < 1) return false;
  const probe = new Date(year, month - 1, day);
  return (
    probe.getFullYear() === year &&
    probe.getMonth() === month - 1 &&
    probe.getDate() === day
  );
}

/**
 * 解析 18 位公民身份证号，带出出生年月与性别。
 * 只在本机解析，不提交、不保存身份证号；出生年月仍须与档案原件核对。
 */
export function parseIdCard(value) {
  const text = String(value || "").trim().toUpperCase();
  if (!text) return { ok: false, error: "请填写 18 位身份证号" };
  if (!/^\d{17}[\dX]$/.test(text))
    return { ok: false, error: "身份证号须为 18 位，末位可为 X" };

  let sum = 0;
  for (let index = 0; index < 17; index += 1) {
    sum += Number(text[index]) * ID_WEIGHTS[index];
  }
  if (ID_CHECK_CODES[sum % 11] !== text[17])
    return { ok: false, error: "身份证号校验位不正确，请核对原件" };

  const year = Number(text.slice(6, 10));
  const month = Number(text.slice(10, 12));
  const day = Number(text.slice(12, 14));
  const birthDate = `${text.slice(6, 10)}-${text.slice(10, 12)}-${text.slice(12, 14)}`;
  if (year < 1900 || !validDateText(birthDate))
    return { ok: false, error: "身份证号中的出生日期无效，请核对原件" };
  if (birthDate > isoToday())
    return { ok: false, error: "身份证号中的出生日期晚于今天，请核对原件" };

  return {
    ok: true,
    birthDate,
    birthLabel: `${year}年${month}月${day}日`,
    gender: Number(text[16]) % 2 === 1 ? "male" : "female",
  };
}

/** 某个日期的周岁；未到生日按上一周岁计算（与后端 age_on 同口径）。 */
export function ageOn(birthDate, onDate) {
  const birth = dateOnly(birthDate);
  const on = dateOnly(onDate);
  if (!validDateText(birth) || !validDateText(on)) return null;
  const birthYear = Number(birth.slice(0, 4));
  const onYear = Number(on.slice(0, 4));
  let years = Math.max(0, onYear - birthYear);
  const thisYearBirthday = addCalendarMonths(birth, years * 12);
  if (thisYearBirthday && on < thisYearBirthday) years -= 1;
  return Math.max(0, years);
}

/** 满 N 周岁的当天；这一天起即视为已满。 */
export function fullAgeDate(birthDate, years = MIN_AGE_AT_APPLICATION) {
  if (!validDateText(birthDate)) return null;
  return addCalendarMonths(dateOnly(birthDate), years * 12);
}

/** 年满 18 周岁、申请满 6 个月两条门槛的合并结果，供材料登记使用。 */
export function applicationDateChecks({ birthDate, applicationDate }) {
  const checks = [];
  const date = dateOnly(applicationDate);
  const birth = dateOnly(birthDate);

  if (!date) {
    checks.push({
      key: "application_date",
      title: "入党申请书落款",
      status: "pending",
      label: "待填写",
      message: "入党申请书须填写本人签字落款日期，用于核验申请时年满18周岁与申请满6个月。",
    });
    return checks;
  }

  if (date > isoToday()) {
    checks.push({
      key: "application_future",
      title: "落款日期",
      status: "invalid",
      label: "日期无效",
      message: "材料落款日期不能晚于今天。",
    });
  }

  if (!birth) {
    checks.push({
      key: "application_birth",
      title: "申请时年龄",
      status: "unknown",
      label: "缺出生年月",
      message:
        "档案缺少出生年月，无法核验落款时是否年满18周岁。请先在「补录档案信息」登记出生年月，系统不用身份证号反推档案。",
    });
    return checks;
  }

  if (date < birth) {
    checks.push({
      key: "application_before_birth",
      title: "落款日期",
      status: "invalid",
      label: "早于出生",
      message: `落款日期早于出生年月（${birth}），请核对档案原件。`,
    });
    return checks;
  }

  const age = ageOn(birth, date);
  const eighteenth = fullAgeDate(birth);
  if (age < MIN_AGE_AT_APPLICATION) {
    checks.push({
      key: "application_age",
      title: "申请时年龄",
      status: "invalid",
      label: `${age} 周岁`,
      message: `按落款日期仅 ${age} 周岁，未满18周岁，不能登记为有效入党申请。本人于 ${eighteenth} 满18周岁，申请书落款不得早于该日。`,
    });
  } else {
    checks.push({
      key: "application_age",
      title: "申请时年龄",
      status: "ok",
      label: `${age} 周岁`,
      message: `落款时已满18周岁，符合申请条件（满18周岁日为 ${eighteenth}）。`,
    });
  }

  const earliestActivist = addCalendarMonths(date, MIN_MONTHS_APPLICATION_TO_ACTIVIST);
  checks.push({
    key: "application_six_months",
    title: "申请满6个月",
    status: "info",
    label: "可推算",
    message: `以本份落款为锚点，最早可于 ${earliestActivist} 之后确定为入党积极分子；确定日期不得早于该日。`,
  });
  return checks;
}

/**
 * 阶段流转前的时限体检。
 * stage 为当前阶段中文标签，targetStage 为目标阶段中文标签。
 */
export function transitionChecks({
  stage,
  targetStage,
  birthDate,
  applicationDate,
  activistOn,
  decisionDate,
}) {
  const decision = dateOnly(decisionDate);
  const checks = [];
  const toActivist = stage === "入党申请人" && targetStage === "入党积极分子";
  const toCandidate = stage === "入党积极分子" && targetStage === "发展对象";

  if (!toActivist && !toCandidate) return checks;

  if (!decision) {
    checks.push({
      key: "decision_date",
      title: "决定日期",
      status: "pending",
      label: "待填写",
      message: "请填写支委会研究确定的实际日期，系统据此刻算时限。",
    });
    return checks;
  }

  if (decision > isoToday()) {
    checks.push({
      key: "decision_future",
      title: "决定日期",
      status: "invalid",
      label: "日期无效",
      message: "决定日期不能晚于今天。",
    });
  }

  if (toActivist) {
    const birth = dateOnly(birthDate);
    const application = dateOnly(applicationDate);
    if (!application) {
      checks.push({
        key: "application_anchor",
        title: "申请满6个月",
        status: "unknown",
        label: "缺申请书",
        message:
          "尚无已核验的入党申请书落款日期，无法核算是否申请满6个月。请先登记入党申请书并核验通过。",
      });
    } else {
      if (decision < application) {
        checks.push({
          key: "decision_before_application",
          title: "决定日期",
          status: "invalid",
          label: "早于申请",
          message: `决定日期早于入党申请书落款日期（${application}），请核对。`,
        });
      }
      const earliest = addCalendarMonths(application, MIN_MONTHS_APPLICATION_TO_ACTIVIST);
      const days = Math.round(
        (new Date(`${earliest}T00:00:00`) - new Date(`${decision}T00:00:00`)) / 86400000,
      );
      if (decision < earliest) {
        checks.push({
          key: "six_months",
          title: "申请满6个月",
          status: "overdue",
          label: "未满6个月",
          message: `申请书落款 ${application}，须满6个月才能确定为入党积极分子，最早可于 ${earliest} 办理（还差 ${Math.abs(days)} 天）。`,
        });
      } else {
        checks.push({
          key: "six_months",
          title: "申请满6个月",
          status: "ok",
          label: "已满足",
          message: `申请书落款 ${application}，至决定日期已满6个月。`,
        });
      }
    }

    if (!birth) {
      checks.push({
        key: "age_at_application",
        title: "申请时年满18周岁",
        status: "unknown",
        label: "缺出生年月",
        message: "档案缺少出生年月，无法核验申请时是否年满18周岁，请先补录档案。",
      });
    } else if (application) {
      const age = ageOn(birth, application);
      checks.push({
        key: "age_at_application",
        title: "申请时年满18周岁",
        status: age < MIN_AGE_AT_APPLICATION ? "invalid" : "ok",
        label: `${age} 周岁`,
        message:
          age < MIN_AGE_AT_APPLICATION
            ? `申请书落款时仅 ${age} 周岁，未满18周岁，不能确定为入党积极分子。`
            : `申请书落款时 ${age} 周岁，已满18周岁。`,
      });
    }
    return checks;
  }

  if (toCandidate) {
    const activist = dateOnly(activistOn);
    if (!activist) {
      checks.push({
        key: "activist_anchor",
        title: "培养满1年",
        status: "unknown",
        label: "缺阶段日期",
        message: "缺少进入入党积极分子的日期，无法核算培养是否满1年，请核对阶段变更记录。",
      });
      return checks;
    }
    const earliest = addCalendarDays(activist, MIN_DAYS_ACTIVIST_TO_CANDIDATE);
    const days = Math.round(
      (new Date(`${earliest}T00:00:00`) - new Date(`${decision}T00:00:00`)) / 86400000,
    );
    if (decision < earliest) {
      checks.push({
        key: "one_year",
        title: "培养满1年",
        status: "overdue",
        label: "未满1年",
        message: `进入积极分子日期 ${activist}，须培养满1年才能确定为发展对象，最早可于 ${earliest} 办理（还差 ${Math.abs(days)} 天）。`,
      });
    } else {
      checks.push({
        key: "one_year",
        title: "培养满1年",
        status: "ok",
        label: "已满足",
        message: `进入积极分子日期 ${activist}，至决定日期已满1年。`,
      });
    }
  }
  return checks;
}

/** 是否已经早于最早可办理日期——用于把提交按钮状态与提示对齐。 */
export function hasBlockingCheck(checks) {
  return (checks || []).some((check) =>
    ["invalid", "overdue"].includes(check.status),
  );
}

/**
 * 补录出生年月时的门槛速查：由出生年月与已有历史日期推导出的三个关键时点。
 * 用于让录入人当场看到"这个出生年月意味着申请书最早能写哪天"。
 */
export function profileDateChecks({ birthDate, applicationDate, activistOn }) {
  const birth = dateOnly(birthDate);
  const checks = [];
  if (!validDateText(birth)) return checks;

  const eighteenth = fullAgeDate(birth);
  if (birth > isoToday()) {
    checks.push({
      key: "birth_future",
      title: "出生年月",
      status: "invalid",
      label: "日期无效",
      message: "出生年月不能晚于今天，请核对档案原件。",
    });
    return checks;
  }

  checks.push({
    key: "adult_on",
    title: "满18周岁",
    status: "info",
    label: eighteenth,
    message: `本人于 ${eighteenth} 年满18周岁；入党申请书落款不得早于该日，早于该日的申请不能登记为有效申请。`,
  });

  const application = dateOnly(applicationDate);
  if (application) {
    const age = ageOn(birth, application);
    const blocked = age !== null && age < MIN_AGE_AT_APPLICATION;
    checks.push({
      key: "existing_application",
      title: "已登记申请落款",
      status: blocked ? "invalid" : "ok",
      label: `${application} · ${age} 周岁`,
      message: blocked
        ? `现有入党申请书落款时仅 ${age} 周岁，未满18周岁，需按原件核对落款日期或申请资格。`
        : `现有入党申请书落款时 ${age} 周岁，已满18周岁。`,
    });
    checks.push({
      key: "activist_earliest",
      title: "可确定积极分子",
      status: "info",
      label: addCalendarMonths(application, MIN_MONTHS_APPLICATION_TO_ACTIVIST),
      message: `申请满6个月，最早可于 ${addCalendarMonths(application, MIN_MONTHS_APPLICATION_TO_ACTIVIST)} 之后确定为入党积极分子。`,
    });
  }

  const activist = dateOnly(activistOn);
  if (activist) {
    const earliest = addCalendarDays(activist, MIN_DAYS_ACTIVIST_TO_CANDIDATE);
    checks.push({
      key: "candidate_earliest",
      title: "可确定发展对象",
      status: "info",
      label: earliest,
      message: `积极分子培养满1年，最早可于 ${earliest} 之后确定为发展对象。`,
    });
  }
  return checks;
}


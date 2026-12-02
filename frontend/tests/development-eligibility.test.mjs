import assert from "node:assert/strict";
import test from "node:test";

import {
  ageOn,
  applicationDateChecks,
  fullAgeDate,
  hasBlockingCheck,
  parseIdCard,
  profileDateChecks,
  transitionChecks,
} from "../src/development-eligibility.js";

// 11010119900307581 + 校验位 6 → 1990-03-07 出生，第17位为奇数=男
const VALID_ID = "110101199003075816";

test("parseIdCard 解析出生年月与性别", () => {
  const parsed = parseIdCard(VALID_ID);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.birthDate, "1990-03-07");
  assert.equal(parsed.gender, "male");
});

test("parseIdCard 拒绝校验位错误与非 18 位", () => {
  assert.equal(parseIdCard("110101199003075817").ok, false);
  assert.equal(parseIdCard("11010119900307581").ok, false);
  assert.equal(parseIdCard("").ok, false);
});

test("ageOn 按生日当天满周岁", () => {
  assert.equal(ageOn("1990-03-07", "2008-03-07"), 18);
  assert.equal(ageOn("1990-03-07", "2008-03-06"), 17);
  assert.equal(fullAgeDate("1990-03-07"), "2008-03-07");
});

test("申请书落款未满18周岁判为无效", () => {
  const checks = applicationDateChecks({
    birthDate: "1990-03-07",
    applicationDate: "2008-03-06",
  });
  assert.equal(
    checks.some((item) => item.status === "invalid"),
    true,
  );
  assert.equal(hasBlockingCheck(checks), true);
});

test("申请书落款满18周岁并给出满6个月的最早日期", () => {
  const checks = applicationDateChecks({
    birthDate: "1990-03-07",
    applicationDate: "2008-03-07",
  });
  assert.equal(hasBlockingCheck(checks), false);
  const six = checks.find((item) => item.key === "application_six_months");
  assert.match(six.message, /2008-09-07/);
});

test("缺少出生年月时不推算，提示缺档", () => {
  const checks = applicationDateChecks({
    birthDate: "",
    applicationDate: "2026-01-01",
  });
  assert.equal(
    checks.some((item) => item.status === "unknown"),
    true,
  );
  assert.equal(hasBlockingCheck(checks), false);
});

test("申请满6个月才能确定为积极分子", () => {
  const early = transitionChecks({
    stage: "入党申请人",
    targetStage: "入党积极分子",
    birthDate: "1990-03-07",
    applicationDate: "2026-01-01",
    decisionDate: "2026-06-30",
  });
  assert.equal(
    early.some((item) => item.status === "overdue"),
    true,
  );
  assert.match(
    early.find((item) => item.key === "six_months").message,
    /2026-07-01/,
  );

  const ok = transitionChecks({
    stage: "入党申请人",
    targetStage: "入党积极分子",
    birthDate: "1990-03-07",
    applicationDate: "2026-01-01",
    decisionDate: "2026-07-01",
  });
  assert.equal(hasBlockingCheck(ok), false);
});

test("积极分子满1年才能确定为发展对象", () => {
  const early = transitionChecks({
    stage: "入党积极分子",
    targetStage: "发展对象",
    activistOn: "2024-01-01",
    decisionDate: "2024-12-30",
  });
  assert.equal(
    early.some((item) => item.status === "overdue"),
    true,
  );
  assert.match(
    early.find((item) => item.key === "one_year").message,
    /2024-12-31/,
  );

  const ok = transitionChecks({
    stage: "入党积极分子",
    targetStage: "发展对象",
    activistOn: "2024-01-01",
    decisionDate: "2024-12-31",
  });
  assert.equal(hasBlockingCheck(ok), false);
});

test("无关流转不产生时限提示", () => {
  const checks = transitionChecks({
    stage: "发展对象",
    targetStage: "预备党员",
    decisionDate: "2026-12-01",
  });
  assert.equal(checks.length, 0);
});

test("补录出生年月时给出三个关键时点", () => {
  const checks = profileDateChecks({
    birthDate: "1990-03-07",
    applicationDate: "2008-03-07",
    activistOn: "2010-01-01",
  });
  const keys = checks.map((item) => item.key);
  assert.deepEqual(keys, [
    "adult_on",
    "existing_application",
    "activist_earliest",
    "candidate_earliest",
  ]);
  assert.equal(checks[0].label, "2008-03-07");
});

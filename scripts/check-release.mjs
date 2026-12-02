#!/usr/bin/env node
// 上线前一键验收：默认运行前端门禁；--backend 追加后端质量门禁；
// --with-model 追加真实模型评测（会产生模型调用费用）。
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
const BACKEND = path.join(ROOT, "backend");
const args = new Set(process.argv.slice(2));
const backendRequested = args.has("--backend") || process.env.CHECK_BACKEND === "1";

function pythonBin() {
  const candidates = [
    process.env.PYTHON,
    path.join(ROOT, ".venv", "Scripts", "python.exe"),
    path.join(ROOT, ".venv", "bin", "python"),
  ].filter(Boolean);
  return candidates.find((item) => item === "python" || fs.existsSync(item)) || "python";
}

const PYTHON = pythonBin();
const results = [];

function run(name, command, commandArgs, cwd = ROOT) {
  const started = Date.now();
  process.stdout.write(`\n== ${name} ==\n`);
  const result = spawnSync(command, commandArgs, {
    cwd,
    stdio: "inherit",
    shell: process.platform === "win32",
  });
  const seconds = ((Date.now() - started) / 1000).toFixed(1);
  const code = result.status ?? 1;
  results.push({ name, code, seconds });
  if (code !== 0) {
    console.error(`\n验收失败：${name}（${seconds}s）`);
    summary();
    process.exit(code);
  }
}

function summary() {
  console.log("\n验收结果");
  for (const item of results) {
    console.log(`  ${item.code === 0 ? "通过" : "失败"}  ${item.name}（${item.seconds}s）`);
  }
}

function npm(script) {
  return process.platform === "win32"
    ? ["npm.cmd", ["run", script]]
    : ["npm", ["run", script]];
}

const frontendSteps = [
  ["前端 lint", "lint"],
  ["前端与开发入口测试", "test"],
  ["React 页面冒烟", "test:ui"],
  ["前端构建", "build"],
  ["首屏与图片预算", "check:budget"],
  ["凭据与私钥扫描", "check:secrets"],
  ["Sites 兼容", "test:sites"],
];

for (const [name, script] of frontendSteps) {
  const [command, commandArgs] = npm(script);
  run(name, command, commandArgs);
}

if (backendRequested) {
  if (Number(process.versions.node.split(".")[0]) < 24) {
    console.warn(
      "\n提示：后端门禁中的 Vue 参考前端检查需要 Node 24；当前为 " +
        process.versions.node +
        "，如失败请使用 Node 24 运行。",
    );
  }
  const heads = spawnSync(PYTHON, ["-m", "alembic", "heads"], {
    cwd: BACKEND,
    encoding: "utf8",
    env: { ...process.env, PYTHONIOENCODING: "utf-8" },
  });
  const lines = (heads.stdout || "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.includes("(head)"));
  if (heads.status !== 0 || lines.length !== 1) {
    console.error("\n迁移头检查失败：应存在且仅存在一个 head。");
    if (heads.stderr) console.error(heads.stderr.trim());
    summary();
    process.exit(1);
  }
  console.log(`\n== 迁移单一头检查 ==\n${lines[0]}`);
  results.push({ name: "迁移单一头检查", code: 0, seconds: "0.0" });
  run(
    "后端格式、静态检查、类型与覆盖率门禁",
    PYTHON,
    ["scripts/module6_acceptance.py", "quality", "--report-dir", "tmp/module6-quality"],
    BACKEND,
  );
}

if (args.has("--with-model")) {
  run(
    "智能体真实模型评测",
    PYTHON,
    ["tests/evaluation/run_agent_evaluation.py", "--threshold", "0.8"],
    BACKEND,
  );
}

summary();
console.log(
  "\n人工验收仍需按 docs/release-acceptance.md 逐项确认；自动化通过不等于学校制度确认或生产验收完成。",
);

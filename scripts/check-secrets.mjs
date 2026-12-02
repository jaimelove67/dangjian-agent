// 检查已跟踪文件里是否存在凭据、私钥或本地运行产物。
// 只扫描 git 索引中的文件，未跟踪的本机文件由 .gitignore 负责。
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
const MAX_FILE_BYTES = 2 * 1024 * 1024;

const forbiddenPaths = [
  { pattern: /^uploads\//, reason: "业务原件不得入库" },
  { pattern: /^audit-spool\//, reason: "审计暂存不得入库" },
  { pattern: /^logs\//, reason: "运行日志不得入库" },
  { pattern: /(^|\/)tmp\//, reason: "临时文件不得入库" },
  { pattern: /(^|\/)\.env$/, reason: "环境变量文件不得入库（请使用 .env.example）" },
  { pattern: /(账号密码|凭据)/, reason: "明文账号或密码文件不得入库" },
  { pattern: /(^|\/)credentials?\.(txt|json|ya?ml)$/i, reason: "凭据文件不得入库" },
  { pattern: /(^|\/)secrets?\.(txt|json|ya?ml)$/i, reason: "密钥文件不得入库" },
];

const secretPatterns = [
  {
    pattern: /-----BEGIN (RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----/,
    reason: "包含私钥内容",
  },
  {
    pattern: /\bAKIA[0-9A-Z]{16}\b/,
    reason: "疑似 AWS Access Key",
  },
  {
    pattern: /\bgh[pousr]_[A-Za-z0-9]{36,}\b/,
    reason: "疑似 GitHub Token",
  },
  {
    pattern: /\bsk-[A-Za-z0-9]{32,}\b/,
    reason: "疑似模型服务密钥",
  },
];

function trackedFiles() {
  const output = execFileSync("git", ["ls-files", "-z"], {
    cwd: ROOT,
    encoding: "utf8",
    maxBuffer: 32 * 1024 * 1024,
  });
  return output.split("\0").filter(Boolean);
}

function looksBinary(buffer) {
  const sample = buffer.subarray(0, 8000);
  return sample.includes(0);
}

const failures = [];
const files = trackedFiles();

for (const file of files) {
  for (const rule of forbiddenPaths) {
    if (rule.pattern.test(file)) {
      failures.push(`${file}: ${rule.reason}`);
    }
  }

  const absolute = path.join(ROOT, file);
  let stat;
  try {
    stat = fs.statSync(absolute);
  } catch {
    continue;
  }
  if (!stat.isFile() || stat.size > MAX_FILE_BYTES) continue;

  const buffer = fs.readFileSync(absolute);
  if (looksBinary(buffer)) continue;
  const text = buffer.toString("utf8");

  for (const rule of secretPatterns) {
    const match = rule.pattern.exec(text);
    if (!match) continue;
    const line = text.slice(0, match.index).split("\n").length;
    failures.push(`${file}:${line}: ${rule.reason}`);
  }
}

if (failures.length) {
  console.error(`发现 ${failures.length} 处不允许入库的内容：`);
  for (const failure of failures) console.error(`  - ${failure}`);
  console.error("\n请移除文件或改用 .env.example / 外部密钥管理。");
  process.exit(1);
}

console.log(`凭据检查通过：${files.length} 个已跟踪文件未发现私钥或凭据。`);

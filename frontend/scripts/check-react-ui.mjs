// React 前端端到端冒烟：按角色登录后逐个进入侧栏可见页面，
// 检查页面未崩溃、未被权限拦截、未出现空白内容。
// 本地用法：npm run test:ui
// 已有运行中的前端时：REACT_UI_BASE_URL=http://127.0.0.1:4173 npm run test:ui
import { spawn } from "node:child_process";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const VITE_BIN = path.resolve(ROOT, "..", "node_modules", "vite", "bin", "vite.js");
const DEMO_PASSWORD = "123456";

function freePort(start) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", () => {
      if (start > 4200) reject(new Error("没有可用的本地端口"));
      else resolve(freePort(start + 1));
    });
    server.listen(start, "127.0.0.1", () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

async function waitForServer(url, timeoutMs = 60000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url);
      if (response.ok) return;
    } catch {
      // 服务尚未监听，继续等待。
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`前端服务在 ${timeoutMs / 1000}s 内未就绪：${url}`);
}

const failures = [];
const visited = [];

function fail(message) {
  failures.push(message);
}

async function login(page, base, username) {
  await page.goto(`${base}/#/login`);
  await page.evaluate(() => sessionStorage.clear());
  await page.reload();
  await page.waitForSelector('input[name="username"]', { timeout: 15000 });
  await page.fill('input[name="username"]', username);
  await page.fill('input[name="password"]', DEMO_PASSWORD);
  await page.click("button.login-submit");
  await page.waitForSelector(".app-shell", { timeout: 20000 });
  await page.waitForFunction(
    () => (document.querySelector(".page-content")?.innerText || "").trim().length > 0,
    null,
    { timeout: 20000 },
  );
}

async function visit(page, route, role) {
  await page.evaluate((target) => {
    window.location.hash = `#/${target}`;
  }, route);
  try {
    await page.waitForFunction(
      () => {
        const content = document.querySelector(".page-content");
        if (!content) return false;
        const text = content.innerText.trim();
        return text.length > 10 && !text.startsWith("正在加载");
      },
      null,
      { timeout: 20000 },
    );
  } catch {
    fail(`${role} / ${route}：页面在 20s 内未渲染内容`);
    return;
  }
  const text = await page.locator(".page-content").innerText();
  if (text.includes("页面不存在")) fail(`${role} / ${route}：显示“页面不存在”`);
  if (text.includes("当前账号无此页面的访问权限"))
    fail(`${role} / ${route}：显示“无访问权限”`);
  if (/无法连接|系统服务暂时无法/.test(text) && !text.includes("本地工作区"))
    fail(`${role} / ${route}：出现服务不可用提示`);
  visited.push(`${role} / ${route}`);
}

async function sidebarRoutes(page) {
  return page.$$eval(".sidebar a[href^='#/']", (links) =>
    [...new Set(links.map((link) => link.getAttribute("href").slice(2)))],
  );
}

async function schoolRoutes(page) {
  const groups = await page.$$(".school-primary-nav");
  if (groups.length !== 7) fail(`学校管理员一级导航应为 7 组，实际 ${groups.length} 组`);
  const routes = new Set();
  for (const group of groups) {
    // 首个分组通常已展开；重复点击会收起，导致漏采该组二级页面。
    if ((await group.getAttribute("aria-expanded")) !== "true") {
      await group.click();
    }
    const hrefs = await page.$$eval(".school-subnav-link", (links) =>
      links.map((link) => link.getAttribute("href").slice(2)),
    );
    hrefs.forEach((href) => routes.add(href));
  }
  return [...routes];
}

async function main() {
  let server;
  let base = process.env.REACT_UI_BASE_URL;
  if (!base) {
    const port = await freePort(4173);
    base = `http://127.0.0.1:${port}`;
    server = spawn(process.execPath, [VITE_BIN, "--host", "127.0.0.1", "--port", String(port), "--strictPort"], {
      cwd: ROOT,
      stdio: "ignore",
    });
    server.on("exit", (code) => {
      if (code && !process.exitCode) fail(`前端开发服务异常退出（code ${code}）`);
    });
    await waitForServer(base);
  }

  const browser = await chromium.launch();
  const context = await browser.newContext();
  const page = await context.newPage();
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    const text = message.text();
    if (/favicon|Download the React DevTools|Failed to load resource: .*404/i.test(text)) return;
    pageErrors.push(text);
  });

  try {
    // 平台管理员：六个一级入口全部可进入。
    await login(page, base, "platform");
    const platformRoutes = await sidebarRoutes(page);
    const platformLabels = await page.$$eval(".sidebar a[href^='#/'] span", (items) =>
      items.map((item) => item.textContent.trim()),
    );
    for (const label of ["平台工作台", "租户管理", "账号与权限", "系统运维", "平台配置", "安全审计"])
      if (!platformLabels.includes(label)) fail(`平台管理员缺少导航：${label}`);
    for (const route of platformRoutes) await visit(page, route, "平台管理员");

    // 学校管理员：七组一级导航及其全部二级页面。
    await login(page, base, "admin");
    const routes = await schoolRoutes(page);
    if (!routes.includes("notifications")) fail("学校管理员缺少站内提醒入口");
    for (const group of ["学校工作台", "组织与党员", "党员发展", "组织生活", "学习教育", "考核与统计", "校级管理"])
      if (!(await page.locator(".school-primary-nav").allInnerTexts()).some((text) => text.includes(group)))
        fail(`学校管理员缺少一级导航：${group}`);
    for (const route of routes) await visit(page, route, "学校管理员");

    // 教师党员：本人档案、个人材料与学习入口。
    await login(page, base, "teacher");
    const memberLabels = await page.$$eval(".sidebar a[href^='#/'] span", (items) =>
      items.map((item) => item.textContent.trim()),
    );
    for (const label of ["本人档案", "个人材料", "我的学习"])
      if (!memberLabels.includes(label)) fail(`教师党员缺少导航：${label}`);
    if (memberLabels.includes("账号设置")) fail("教师党员不应出现“账号设置”入口");
    const memberRoutes = await sidebarRoutes(page);
    if (!memberRoutes.includes("notifications")) fail("教师党员缺少站内提醒入口");
    for (const route of memberRoutes) await visit(page, route, "教师党员");
  } finally {
    await browser.close();
    if (server) server.kill();
  }

  for (const message of pageErrors) fail(`浏览器运行错误：${message}`);

  if (failures.length) {
    console.error(`React UI 冒烟检查失败（${failures.length} 项）：`);
    for (const failure of failures) console.error(`  - ${failure}`);
    process.exit(1);
  }
  console.log(`React UI 冒烟检查通过：${visited.length} 个页面。`);
  console.log(`React UI smoke passed: ${visited.length} pages.`);
}

main().catch((error) => {
  console.error(`React UI 冒烟检查无法执行：${error.message}`);
  process.exit(1);
});

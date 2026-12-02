# 前端性能与资源预算

## 当前基线

| 指标 | 优化前 | 当前 |
| --- | --- | --- |
| 首屏 JS+CSS | 约 1.63MB raw / 448KB gzip | 804KB raw / **216KB gzip** |
| 登录背景图 | 2.25MB PNG | **220KB WebP** |
| `dist/client` 图片总量 | 7.79MB | **450KB** |
| recharts | 登录页预先加载 415KB | 仅在“数据分析”路由加载 |

首屏指 `dist/client/index.html` 直接引用的脚本、模块预加载和样式。预算检查以 gzip 后的传输体积为准。

## 预算规则

`npm run check:budget` 在 `npm run build` 之后执行，当前规则：

- 首屏 JS+CSS gzip 不超过 **300KB**；
- 单张图片不超过 **300KB**；
- `dist/client/assets` 图片总量不超过 **1536KB**。

超过任一项时脚本以非零状态退出，CI 的 `frontend` job 会失败。调整预算时同步修改 `scripts/check-bundle-budget.mjs` 和本文档。

## 路由拆包

`frontend/src/App.jsx` 只保留工作台壳、登录页和账号设置等首屏必需模块。以下页面按路由动态加载：

- `SchoolWorkspace`（学校工作台、审核、发展、统计、通知、校级管理）
- `RoleManagement`（材料接收、审核工作台、发展办理）
- `Activities`（三会一课、主题党日）
- `Members`、`MemberInfo`、`Personal`
- `Workspace`（智能问答、知识库、考核、设置）
- `Analytics`（唯一加载 recharts 的页面）

新增页面时使用 `lazyNamed` 或 `lazy(() => import(...))`，不要把重页面重新写回 `App.jsx` 的静态 import。

## 替换图片

大图源文件放在 `tmp/image-originals/`（已被 `.gitignore` 忽略），生成结果提交到 `frontend/src/assets/images/`。替换源图后执行：

```bash
python scripts/optimize-images.py
```

脚本使用 Pillow，按目标显示尺寸输出 WebP。当前映射：

| 源图 | 输出 | 用途 |
| --- | --- | --- |
| `login-campus.png` | 1024×1536 WebP | 登录页背景 |
| `campus-hero.png` | 1600×733 WebP | Dashboard 组件横幅（当前路由未挂载，保留备用） |
| `home-campus-banner.png` | 1600×600 WebP | 首页横幅背景 |
| `assistant-avatar.png` | 256×256 WebP | 智能体头像 |
| `learning-campus-autumn.webp` | 800×450 WebP | 课程封面 |

图片通过 `src/assets` 导入，Vite 会生成内容指纹；`frontend/public/assets` 只保留体积很小的课程、活动和头像占位图。

## Nginx

`frontend/deploy/nginx-http.conf` 和 `nginx-production.conf` 已启用：

- gzip（JS、CSS、JSON、SVG、XML）；
- 带内容指纹的 `/assets/` 资源一年 immutable 缓存；
- `public/` 下未加指纹的资源只缓存一天；
- `index.html` 不缓存；
- CSP Report-Only、`X-Frame-Options`、`Permissions-Policy` 等安全响应头。

共享响应头定义在 `frontend/deploy/security-headers.conf`，两个 Dockerfile 都会把它复制到 `/etc/nginx/snippets/`。CSP 先以 Report-Only 观察浏览器控制台，确认无违规后再改为正式策略。

## 验收

```bash
npm run build
npm run check:budget
npm test
npm run test:sites
```

如果改动涉及图片或路由拆包，额外检查登录页、学校工作台、材料审核、三会一课、学习课程和数据分析在桌面与窄屏下的实际渲染。

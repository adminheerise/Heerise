# HeeRise 使用说明 / 开发指南

本仓库是当前生产项目：

- **前端**：Hugo（`frontend/hugo-landing/`，主题 `hugo-universal-theme`）
- **后端**：FastAPI（`backend/`）
- **部署**：Firebase Hosting + Google Cloud Run

官网和 Harvus 产品站共用同一个后端。本地开发只需要 Hugo 和 FastAPI 两个服务。

## 生产环境

| 项目 | 地址 |
|------|------|
| **官网** | https://www.heeriseacademy.com |
| **官网备用** | https://heeriseacademy.web.app |
| **Harvus** | https://harvus.ai/ |
| **Harvus 备用** | https://harvus.web.app |
| **官网 API** | https://www.heeriseacademy.com/api/health |
| **产品 API** | https://harvus.ai/api/health |

- Firebase 项目：`heeriseacademy`
- Hosting site `heeriseacademy`：官网
- Hosting site `harvus`：只发布 Career Simulation。`https://harvus.ai/` 直接进入产品
- 两个 site 都把 `/api/**` rewrite 到 Cloud Run `heerise-backend`
- `https://harvus.ai/contact/` 等官网路径返回 404
- 官网 Hero、导航 **Try Harvus**、中段和底部 CTA 都在新标签打开 `https://harvus.ai/`
- Career Simulation 的 OTP 由后端 SMTP 发到用户自己的邮箱，不依赖 `harvus.ai` 收信
- ACC / Lumina 页面目前是 `draft = true`，公开站点不发布

如果本机打开 `https://harvus.ai/` 仍看到 Squarespace 页面，先用公共 DNS 核对：

```powershell
nslookup harvus.ai 8.8.8.8
```

权威记录应返回 `199.36.158.100`。本地路由器如果还缓存旧的 Squarespace A 记录，浏览器会继续打开旧站。可临时把本机 DNS 改成 `8.8.8.8`，或先用 https://harvus.web.app/ 查看产品。

---

## 本地开发

| 服务 | 目录 | 地址 |
|------|------|------|
| Hugo | `frontend/hugo-landing/` | http://localhost:1313 |
| FastAPI | `backend/` | http://localhost:8001 |
| 数据库 | SQLite | 默认 `backend/app.db` |

Hugo 页面在本地把 API 指到 `http://localhost:8001`。生产环境使用同域 `/api`。

当前公开页面包括：

- `/` 官网首页
- `/career-lab/courses/`、`/career-lab/workshop/`
- `/contact/`
- `/career-simulation/` 官网里的 Career Simulation 页面
- `/terms-of-service/`、`/privacy-policy/`
- `/verify/` 邮箱验证

---

## 1. 快速开始

### 1.1 启动后端

Windows：

```powershell
cd E:\Heerise\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:JWT_SECRET="dev_secret"
uvicorn app.main:app --reload --host 0.0.0.0 --port 8001
```

macOS / Linux：

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export JWT_SECRET="dev_secret"
uvicorn app.main:app --reload --port 8001
```

健康检查：`http://localhost:8001/api/health` 应返回 `{"ok": true}`。

本地 API 路径和生产一样，都带 `/api` 前缀，例如 `POST /api/auth/login`。

### 1.2 启动 Hugo

Windows 使用仓库内的 Hugo：

```powershell
cd E:\Heerise\frontend\hugo-landing
E:\Heerise\tools\hugo\hugo.exe server -w
```

macOS / Linux 先安装 Hugo Extended，再执行：

```bash
cd frontend/hugo-landing
hugo server -w
```

打开：

- 官网：http://localhost:1313/
- Career Lab：http://localhost:1313/career-lab/courses/
- Contact：http://localhost:1313/contact/
- Career Simulation：http://localhost:1313/career-simulation/

本地预览默认会按 `hugo.toml` 的 `baseurl` 启动。生产构建要显式指定域名，见下文部署步骤。

### 1.3 生产构建

官网：

```powershell
cd E:\Heerise\frontend\hugo-landing
..\..\tools\hugo\hugo.exe --minify --baseURL "https://www.heeriseacademy.com/"
```

Harvus 产品站：

```powershell
cd E:\Heerise\frontend\hugo-landing
..\..\tools\hugo\hugo.exe --minify --baseURL "https://harvus.ai/" --destination "$env:TEMP\harvus-hugo"
cd E:\Heerise
python scripts\build_harvus_hosting.py --source "$env:TEMP\harvus-hugo"
```

`scripts/build_harvus_hosting.py` 只复制产品需要的文件到 `frontend/harvus-hosting/public/`：

- Career Simulation 首页
- `terms-of-service`、`privacy-policy`
- `css/job-simulation.css`、`js/job-simulation.js` 和相关静态资源
- 产品自己的 `404.html`

---

## 2. 环境变量

后端可读取 `backend/.env`。模板见 `backend/.env.example`。不要把真实密钥提交进仓库。

### 通用

- `JWT_SECRET`：JWT 签名密钥
- `ACCESS_EXPIRES_MIN`：Access token 有效期，默认 30 分钟
- `REFRESH_EXPIRES_DAYS`：Refresh token 有效期，默认 14 天
- `DATABASE_URL`：默认 `sqlite:///./app.db`
- `FRONTEND_BASE`：邮件和支付回跳使用的前端地址。本地默认 `http://localhost:1313`，官网生产为 `https://www.heeriseacademy.com`

### SMTP

未配置 `SMTP_HOST` 时，后端不会真实发信，开发环境会在日志里打印验证信息。

- `SMTP_HOST`、`SMTP_PORT`、`SMTP_SSL`、`SMTP_USER`、`SMTP_PASS`、`SMTP_FROM`
- `MAIL_FROM_VERIFICATION`：验证邮件和 Career Simulation OTP 的发件人，建议使用 `noreply@...`
- `MAIL_FROM_INVOICE`：支付收据发件人

### Career Simulation

Gemini key 只放在后端，浏览器不持有模型密钥。

- `GEMINI_API_KEY`：未设置时，产品走预设内容和 catalog fallback
- `JOB_SIM_GEMINI_API_KEY`：可选，覆盖 Job Simulation 使用的 key
- `JOB_SIM_GEMINI_MODEL`：默认 `gemini-2.5-flash`
- `JOB_SIM_GATE_SECRET`：gate token 签名
- `JOB_SIM_DAILY_LLM_CALLS`：每日 LLM 次数上限，默认 20
- `JOB_SIM_TOKEN_IDLE_DAYS` / `JOB_SIM_TOKEN_ABSOLUTE_DAYS`
- `JOB_SIM_OTP_DISABLED`、`JOB_SIM_OTP_FORCE`、`JOB_SIM_OTP_DEV_RETURN_CODE`
- `JOB_SIM_TURNSTILE_SITE_KEY`、`JOB_SIM_TURNSTILE_SECRET`：未设置时，本地跳过 captcha
- `JOB_SIM_ADMIN_KEY`：管理接口密钥，也可复用 `LUMINA_ADMIN_KEY`

本地没有 SMTP 时，OTP 不会强制开启。生产环境配置了 SMTP 后，首次调用 LLM 前需要邮箱验证码。

### 支付

密钥申请和填写位置见 [docs/PAYMENTS_KEYS_SETUP.md](docs/PAYMENTS_KEYS_SETUP.md)。

- `STRIPE_SECRET_KEY`、`STRIPE_WEBHOOK_SECRET`
- `PAYPAL_CLIENT_ID`、`PAYPAL_CLIENT_SECRET`、`PAYPAL_ENV`
- `PRE_BOOTCAMP_SURVEY_URL`
- `PAYMENTS_NOTIFY_EMAIL`

Webhook：

- Stripe：`https://www.heeriseacademy.com/api/payments/webhooks/stripe`
- PayPal：`https://www.heeriseacademy.com/api/payments/webhooks/paypal`

结账页：

- `/select-method/?product_id=bootcamp-premium`
- `/methods/card/`
- `/methods/paypal/`
- `/methods/google-pay/`
- `/methods/apple-pay/`
- `/checkout/confirmed/`

---

## 3. 当前功能

### 官网

- 首页、Career Lab、Contact、博客、条款和隐私政策
- Contact 表单提交到 `POST /api/contact`
- Career Lab 留资和申请分别走 `POST /api/syllabus/lead`、`POST /api/career-lab/apply`

### Harvus / Career Simulation

用户在 `https://harvus.ai/` 完成：

1. 选择求职路径或探索路径
2. 填写姓名和邮箱
3. 需要时完成 OTP
4. 解析 JD 或选择职业方向
5. 进入 scenario simulation
6. 查看 debrief

主要接口：

- `GET /api/job-sim/status`
- `POST /api/job-sim/register`
- `POST /api/job-sim/otp/request`
- `POST /api/job-sim/otp/verify`
- `POST /api/job-sim/sessions`
- `POST /api/job-sim/llm/*`

### 账号接口

这些接口仍由 FastAPI 提供：

- `POST /api/auth/register`、`POST /api/auth/login`、`POST /api/auth/refresh`、`POST /api/auth/logout`
- `GET /api/auth/verify-email`、`POST /api/auth/resend-verification`
- `GET /api/me`、`GET /api/me/profile`、`PUT /api/me/profile`
- `GET /api/admin/stats`、`GET /api/admin/users`

开发环境把用户设为 admin：双击 `backend/tools/make_admin.bat`，按提示输入邮箱。

---

## 4. 部署

前置条件：

- 已安装 `gcloud`、`firebase` CLI
- 已登录：`firebase login`、`gcloud auth login`
- 当前项目：`heeriseacademy`

| 更新内容 | 操作 |
|----------|------|
| 仅官网 | 构建官网 Hugo，然后 `firebase deploy --only hosting:academy` |
| 仅 Harvus | 用 `https://harvus.ai/` 构建，再运行 `scripts/build_harvus_hosting.py`，然后 `firebase deploy --only hosting:harvus` |
| 官网和产品都改了 | 两边都构建后执行 `firebase deploy --only hosting:academy,hosting:harvus` |
| 仅后端 | 在 `backend/` 执行 `gcloud run deploy heerise-backend --source . --region us-central1 --allow-unauthenticated` |
| 前后端 | 先部署需要更新的 Hosting site，再部署 Cloud Run |

Windows：

```powershell
cd E:\Heerise\frontend\hugo-landing
..\..\tools\hugo\hugo.exe --minify --baseURL "https://www.heeriseacademy.com/"
..\..\tools\hugo\hugo.exe --minify --baseURL "https://harvus.ai/" --destination "$env:TEMP\harvus-hugo"
cd E:\Heerise
python scripts\build_harvus_hosting.py --source "$env:TEMP\harvus-hugo"
firebase deploy --only hosting:academy,hosting:harvus
```

macOS / Linux：

```bash
cd frontend/hugo-landing
hugo --minify --baseURL "https://www.heeriseacademy.com/"
hugo --minify --baseURL "https://harvus.ai/" --destination /tmp/harvus-hugo
cd ../..
python scripts/build_harvus_hosting.py --source /tmp/harvus-hugo
firebase deploy --only hosting:academy,hosting:harvus
```

后端：

```powershell
cd E:\Heerise\backend
gcloud run deploy heerise-backend --source . --region us-central1 --allow-unauthenticated
```

首次部署如果还没有环境变量，再补 `JWT_SECRET`、`FRONTEND_BASE` 等。后续只更新代码时不要带 `--set-env-vars`，避免覆盖 Cloud Run 上已有配置。

验证：

- https://www.heeriseacademy.com
- https://harvus.ai/ 直接打开 Career Simulation
- https://harvus.ai/contact/ 返回 404
- https://harvus.ai/api/health 返回 `{"ok": true}`
- https://www.heeriseacademy.com/api/health 返回 `{"ok": true}`

`main` 分支的 GitHub Actions 会构建官网和 Harvus，并部署两个 Hosting site。后端仍按 workflow 单独部署。

常见问题：

| 问题 | 处理 |
|------|------|
| `firebase deploy` Authentication Error | `firebase login --reauth` |
| `gcloud` 提示 reauthentication failed | `gcloud auth login` |
| 后端部署找不到 Dockerfile | 必须在 `backend/` 目录执行 |
| Windows 找不到 Hugo | 使用 `tools\hugo\hugo.exe` |
| `harvus.ai` 仍显示 Squarespace | 检查本地 DNS 是否还指向旧 A 记录 |

CORS 当前允许官网域名，以及 `https://harvus.ai`、`https://www.harvus.ai`、`https://harvus.web.app`。

---

## 5. Docker

`docker compose` 会启动 Hugo/Nginx 前端和 FastAPI 后端。这是本地或单机启动方式，不会替代 Firebase 上的两个 Hosting site。

```bash
docker compose up -d --build
```

- 前端：http://localhost:8080
- 健康检查：http://localhost:8080/api/health

停止：

```bash
docker compose down
```

如需清空数据库卷：

```bash
docker compose down -v
```

可在项目根目录放 `.env`，供 Compose 读取：

```env
JWT_SECRET=replace_with_a_strong_secret
FRONTEND_BASE=http://localhost:8080
```

---

## 6. 排查

- 页面请求失败时，先打开对应环境的 `/api/health`
- 本地 Hugo 默认请求 `http://localhost:8001`，后端需要监听这个端口
- `ModuleNotFoundError: dotenv` 时，重新执行 `pip install -r requirements.txt`
- 后端启动时会 `create_all` 建表，适合当前开发方式
- Hugo 主题在 `frontend/hugo-landing/themes/hugo-universal-theme/`，页面定制放在 `frontend/hugo-landing/layouts/`

# 人脸识别登录模块 — 环境准备与启动指南

> 本文档面向**从零开始**在新机器上把 WellLog 人脸识别登录跑起来的人（含从 Git 拉取仓库的协作者）。
> 按顺序执行即可。人脸识别涉及三个组件：人脸识别服务（Python）、后端（Spring Boot）、前端（Vue），外加一套 Docker 基础服务。

---

## 1. 功能概览

人脸识别登录模块提供：

- **初始注册 + 特征提取与存储**：三步注册/个人中心录入，YuNet 检测 + SFace 提取 128 维特征向量，存入本地嵌入式 Qdrant 向量库。
- **人脸登录 / 登出**：登录页提供「人脸登录 / 密码登录」双入口；登出与撤销/暂停/管理员清除时吊销全部人脸会话。
- **更新与管理**：用户可重录（更新模板）、暂停/恢复、撤销；管理员可查看登记、清除模板、要求重录。
- **隐私管控与隔离**：授权记录（版本/时间/用途/撤回）、录入强制勾选授权、账号级模板隔离、回环监听、目录 `0o700`、日志脱敏。
- **个性化功能**：登录自主开关（A）、仓库共享终端锁屏（B）、关键操作二次核验（C，密码/人脸）、采集辅助（D，大字+语音+过暗/模糊检测）、运行看板（E）。

---

## 2. 架构总览

```
┌──────────────┐   摄像头帧(JSON base64)    ┌─────────────────────┐
│  前端 Vue3    │ ─────────────────────────▶ │  后端 Spring Boot    │
│  :5173       │  挑战/核验/录入/状态        │  :8088               │
└──────────────┘ ◀───────────────────────── └──────────┬──────────┘
                                                       │ 共享密钥 FACE_SERVICE_KEY
                                                       ▼
                                            ┌─────────────────────┐
                                            │ 人脸识别服务 Python   │
                                            │  :8091 (127.0.0.1)  │
                                            │  YuNet+SFace+FaceMesh│
                                            │  向量库 Qdrant(本地) │
                                            └─────────────────────┘
```

| 组件 | 技术 | 端口 | 说明 |
| --- | --- | --- | --- |
| 人脸识别服务 | Python 3.12 · FastAPI · OpenCV · MediaPipe · Qdrant | 8091 | 本机 CPU 推理，模型/向量都在本地 |
| 后端 | Java 17+ · Spring Boot 3.5 | 8088 | 业务流程、挑战/会话、审计、授权 |
| 前端 | Vue 3 · Vite · Element Plus | 5173 | 工作台与人脸采集/设置界面 |
| 基础服务 | Docker：MySQL 8 · Redis 7 · RabbitMQ | 3306/6379/5672 | 数据、挑战会话、通知队列 |

人脸服务与后端通过 `FACE_SERVICE_KEY` 共享密钥互认；人脸服务**只监听回环地址**，不对外暴露。

---

## 3. 环境要求

| 依赖 | 版本 | 备注 |
| --- | --- | --- |
| JDK | 17+（建议 21） | 后端构建/运行 |
| Node.js | 18+ | 前端 |
| Python | **3.12** | 人脸服务（mediapipe 对版本敏感，必须 3.12） |
| Docker Desktop | 任意近期版本 | MySQL/Redis/RabbitMQ |
| 摄像头 | 可用 | 演示录入/登录需要 |

---

## 4. 首次部署（从零开始）

### 步骤 0：拉取代码

```powershell
git clone <仓库地址> WellLog-Private
cd WellLog-Private
```

### 步骤 1：基础设施（Docker）

1. 启动 Docker Desktop，等待 daemon 就绪（`docker info` 能返回即可）。
2. 准备 `infra/.env`（首次）：

```powershell
if (-not (Test-Path infra/.env)) { Copy-Item infra/.env.example infra/.env }
```

3. 编辑 `infra/.env`，填写本机密码（**不要提交，Git 已忽略**）：

```ini
DB_PASSWORD=你的数据库密码
RABBITMQ_USER=welllog
RABBITMQ_PASSWORD=你的MQ密码
NEO4J_PASSWORD=你的neo4j密码   # 仅知识图谱功能需要
```

4. 启动基础服务：

```powershell
$infraArgs = @('--env-file', 'infra/.env', '-f', 'infra/docker-compose.yml')
docker compose @infraArgs up --wait
docker compose @infraArgs ps
```

> MySQL 首次空卷启动会按文件名顺序执行 `infra/mysql/init/` 下的脚本，
> `10-schema.sql` 已包含人脸所需的 `face_consent`、`face_re_enroll` 表，无需手动建表。

### 步骤 2：人脸识别服务（Python）

```powershell
Set-Location face-auth-service

# 1) 建虚拟环境（Python 3.12）
py -3.12 -m venv .venv

# 2) 安装依赖
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3) 下载模型权重（约 43MB，SHA-256 校验）
.\.venv\Scripts\python.exe download_models.py

# 4) 生成服务间共享密钥（32 字符以上），记住它，后端要用同一个值
$env:FACE_SERVICE_KEY = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')

# 5) 启动（默认 127.0.0.1:8091）
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8091 --no-access-log
```

> 模型下载源：OpenCV Zoo（GitHub `media.githubusercontent.com`）与 Google `storage.googleapis.com`。
> **国内网络可能下载慢/失败**，见「常见问题 1」。

### 步骤 3：后端（Spring Boot）

另开一个 PowerShell 终端，回到仓库根目录：

```powershell
# 1) 构建（首次或代码更新后）
.\mvnw.cmd package -DskipTests

# 2) 设置环境变量（用 infra/.env 里的同一批值）
$env:DB_PASSWORD = '你的数据库密码'        # 与 infra/.env 一致
$env:JWT_SECRET = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
$env:DEEPSEEK_API_KEY = '你的DeepSeek密钥'  # 不用 AI 功能可留空
$env:RABBITMQ_USER = 'welllog'
$env:RABBITMQ_PASSWORD = '你的MQ密码'

# 3) 启用人脸（两个都要设置，且 FACE_SERVICE_KEY 与人脸服务一致）
$env:WMS_FACE_ENABLED = 'true'
$env:FACE_SERVICE_KEY = '和人脸服务第4步相同的密钥'
$env:FACE_SERVICE_URL = 'http://127.0.0.1:8091'   # 默认就是这个，可省略

# 4) 启动（8088）
java '-Dfile.encoding=UTF-8' -jar target/app.jar
```

> 也可用 `.\mvnw.cmd spring-boot:run` 直接跑，但需先确保环境变量已设置。

### 步骤 4：前端（Vue）

再开一个 PowerShell 终端：

```powershell
Set-Location frontend-ai-workbench
npm install
npm run dev
```

前端默认运行在 `http://127.0.0.1:5173`。若后端端口不是 8088，可用环境变量 `VITE_API_BASE` 覆盖。

---

## 5. 启动顺序速查表

| 顺序 | 组件 | 命令 | 端口 |
| --- | --- | --- | --- |
| 1 | 基础设施 | `docker compose @infraArgs up --wait` | 3306/6379/5672 |
| 2 | 人脸服务 | `uvicorn main:app --host 127.0.0.1 --port 8091` | 8091 |
| 3 | 后端 | `java -jar target/app.jar` | 8088 |
| 4 | 前端 | `npm run dev` | 5173 |

> 顺序很重要：后端启动时会探测人脸服务；人脸服务依赖模型与向量目录就绪。

---

## 6. 启动后验证

```powershell
# 人脸服务健康（返回 {"status":"ready",...}）
Invoke-RestMethod http://127.0.0.1:8091/health

# 后端人脸状态（enabled 与 available 都应为 true）
Invoke-RestMethod http://127.0.0.1:8088/user/face/status

# 前端首页（返回 200）
Invoke-WebRequest http://127.0.0.1:5173/ -UseBasicParsing
```

浏览器打开 `http://127.0.0.1:5173/`，登录页应出现「人脸登录」按钮；进入个人中心 →「人脸与登录」可录入、重录、暂停、撤销。

---

## 7. 演示账号

| 账号 | 密码 | 说明 |
| --- | --- | --- |
| `welllog-demo` | `welllog-demo-only` | 演示主账号（WAREHOUSE + ADMIN） |
| `admin` | `123456` | 管理员（人脸看板/用户管理） |
| `pmc` / `warehouse` / `quality` / `inventory` / `worker` | `123456` | 各角色演示账号 |

> 人脸登录前需先在「人脸设置」里为账号录入人脸。

---

## 8. 常见问题排查

### 1. 模型下载失败/超时（国内网络）
`download_models.py` 依赖 GitHub 与 Google 存储。解决方式任选：
- 使用代理后重跑 `download_models.py`；
- 从能正常下载的机器把 `face-auth-service/models/`（3 个文件，约 43MB）整体复制过来（文件已按 SHA-256 校验，复制即可用）。

### 2. 后端 `available=false` 或人脸登录按钮灰
- 检查 `WMS_FACE_ENABLED=true` 且 `FACE_SERVICE_KEY` 两端一致；
- 检查人脸服务 8091 是否在监听、`/health` 是否 `ready`；
- 检查 `FACE_SERVICE_KEY` 是否 ≥ 32 字符。

### 3. 人脸核验一直失败「请重试」
- 确认该账号已录入人脸（个人中心「人脸与登录」显示「已开启」）；
- 采集时保证光线充足、画面内只有本人、按提示眨眼和张嘴。

### 4. 端口占用
- 3306 被占：改 `infra/.env` 的 `MYSQL_HOST_PORT`（如 13306），并给后端设 `SPRING_DATASOURCE_URL`；
- 8088/5173/8091 被占：停掉占用进程或改端口。

### 5. 已有旧数据库、缺人脸表
空卷会自动建表；若是旧卷，手动执行：
`src/main/resources/sql/face_consent.sql` 与 `face_re_enroll.sql`。

---

## 9. 可移植性注意事项

- **模型权重不提交 Git**（`.gitignore` 忽略 `models/`），必须用 `download_models.py` 下载或复制。
- **向量库不提交 Git**（`data/vectors/`），每人/每实例本地自建，账号模板互不串用。
- **密钥只走环境变量**：`FACE_SERVICE_KEY`、`DB_PASSWORD`、`JWT_SECRET` 等均不写入代码/配置/数据库，且 `.env`、`infra/.env` 已被 Git 忽略。
- **不要提交 `face-auth-service/.venv/`**（已忽略），每个环境用 `pip install -r requirements.txt` 重建。
- 日志中不出现采集帧、图像、向量、密码或共享密钥（服务端已做脱敏）。

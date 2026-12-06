# 进度记录（人脸识别模块）

> 记录成员 B 人脸识别模块的实施进度，按时间倒序更新。任务需求见 [TASKS.md](TASKS.md)。

## 2026-12-06

### 已完成

#### 任务三：活体检测（眨眼 + 张嘴动作挑战）

**方案**：MediaPipe FaceLandmarker（478 点 landmark）检测「一次眨眼 + 一次张嘴」，通过后从帧序列筛选正脸帧做识别。识别模型（SFace）不变，历史模板继续有效。

改动清单（三层）：

| 层 | 文件 | 改动 |
| --- | --- | --- |
| Python | `liveness.py`（新增） | FaceMesh + EAR（眨眼）/ MAR（张嘴）计算与动作判定；`assess` 返回正脸帧 |
| Python | `errors.py`（新增） | 抽取 `CaptureError`，消除 engine/liveness 循环依赖 |
| Python | `engine.py` | `_capture` 改为多帧活体检测 + 选帧；初始化/关闭 liveness；新增 `MAX_FRAMES=30` |
| Python | `main.py` | `Capture.frames` 校验 6~30 帧；`MAX_CAPTURE_BODY` 提到 4MB |
| Python | `download_models.py` | 增加 `face_landmarker.task`（3.7MB）下载与 SHA-256 校验 |
| Python | `requirements.txt` | `opencv-python-headless` → `opencv-contrib-python==4.12.0.88`；新增 `mediapipe==1.3.0` |
| Java | `FaceAuthController` / `RegisterController` | `validateFrames` 改为 6~30 帧；`MAX_CAPTURE_BYTES` 4MB |
| Java | `FaceServiceClient` | 新增 `FACE_LIVENESS_FRAMES/BLINK/MOUTH` 错误码文案 |
| 前端 | `FaceCamera.vue` | 连续采集 18 帧（160ms/帧）+「眨眼张嘴」步骤提示；登录/录入/个人中心统一复用 |

**测试**：Python 新增 `test_liveness.py`（7 例，EAR/MAR/眨眼/张嘴/选帧/边界），改造 `test_single_frame.py`/`test_face_api.py`，共 20 例全部通过；Java `FaceAuthControllerTest` 9 例、`AuditServiceImplTest` 等全部通过；前端 `npm run build` 通过。

#### T08 前端：登录审计「登录方式」列 + 「人脸操作」页签

| 文件 | 改动 |
| --- | --- |
| `LoginAuditPage.vue` | 新增「登录记录 / 人脸操作」页签；登录记录增加「登录方式」列（密码/人脸）及筛选（对接 `/audit/login/list` 的 `method` 参数）；人脸操作页签展示登记/重录、撤销/清除、要求重录（对接 `/audit/face/list` 的 `operationType`/`result`） |
| `SysAuditLog.java` | 新增非 DB 字段 `targetUserCode`（人脸操作目标账号） |
| `AuditServiceImpl.java` | `listFaceAudit` 回填目标账号编码 `fillTargetUserInfo` |
| `admin-module.css` | 新增 `admin-tabs` / `admin-tab` 页签样式 |

#### T09 前端：服务状态「重新检查」与「未启用/暂不可用」区分

| 文件 | 改动 |
| --- | --- |
| `AccountFaceSettings.vue` | 个人中心改用 `GET /user/face/status`，区分「未启用」「暂不可用」并展示检查时间，保留「重新检查」 |
| `UserManagePage.vue` | 管理员用户列表改用 `/user/face/status`，服务不可用时「人脸」按钮禁用并提示 |

#### 端到端联调验证（真实环境）

环境：Docker 三容器 healthy + 人脸服务（8091，含 FaceMesh）+ 后端（8088）+ 前端（5173）。

| 场景 | 结果 |
| --- | --- |
| 密码登录 | 成功（welllog-demo / welllog-demo-only） |
| 录入人脸（眨眼 + 张嘴） | 成功，录入正常 |
| 人脸登录（眨眼 + 张嘴） | 成功 |
| 活体拦截（照片/静态图不眨眼张嘴） | 拦截成功，提示「未检测到眨眼/张嘴」 |
| 后端 `GET /user/face/status` | `enabled=true, available=true` |

#### 修复：录入失败后无法直接重试

现象：采集失败后密码被自动清空，导致「开启摄像头」按钮禁用，只能关闭弹窗重新打开才能重录。

| 文件 | 改动 |
| --- | --- |
| `AccountFaceSettings.vue` | `requestEnrollment` / `onCaptureState` 不再在采集结束时清空密码（关闭/重开弹窗仍清空），失败后可直接重试 |
| `AccountFacePage.vue` | 同上 |

#### T01 前端：分步注册页面 + 注册选岗位 + 回归

| 文件 | 改动 |
| --- | --- |
| `RegisterPage.vue`（新增） | 三步注册（账号资料 → 人脸设置 → 完成），人脸设置复用 FaceCamera 多帧活体采集，支持「暂不开通」、刷新恢复（localStorage 存凭证）、采集失败重试不重复建号；步骤一新增「岗位」选择 |
| `FaceCamera.vue` | `requestChallenge` 改为可选（注册采集无需密码确认），无挑战时隐藏倒计时 |
| `router/index.js` | 新增 `/register` guest 路由 |
| `LoginPage.vue` | 新增「注册账号」入口 |
| `RegistrationService.java` | `initiate` 增加 `roleId` 参数，创建账号后分配所选岗位（校验角色有效且非 ADMIN） |
| `RegisterController.java` | `RegisterRequest` 增加 `roleId`；新增公开 `GET /register/roles`（返回非 ADMIN 岗位） |
| `sql/seed_roles.sql`（新增） | 补建 PMC/QUALITY/INVENTORY/WORKER 四个角色（幂等） |

**回归结果**：注册 → 登录全流程实测通过（账号 `qizhi`）。后端 `/register/initiate`、`/{id}`、`/{id}/face`、`/register/roles` 四接口验证正常；注册选岗位（QUALITY）后 `sys_user_role` 正确关联质检员。

**角色分配**：注册时选岗位，后端 `initiate` 分配对应角色（排除 ADMIN）；管理员不开放注册。

#### T04/T07 收尾：个人中心展示细节

| 文件 | 改动 |
| --- | --- |
| `AccountFaceSettings.vue` | 展示授权时间/说明版本/撤回时间；隐私说明改为可展开 `details`（采集内容/用途/保存/撤回方法 + 操作记录）；撤销弹窗补充「吊销所有人脸会话」说明 |

#### 个性化功能 A：人脸登录自主开关（暂停/恢复）

| 文件 | 改动 |
| --- | --- |
| `FaceConsent.java` | 新增 `enabled` 字段（1=允许，0=暂停） |
| `FaceConsentService.java` | 新增 `setEnabled` / `isEnabled`；`recordConsent` 恢复允许登录 |
| `FaceAuthController.java` | 登录校验 `isEnabled`；新增 `POST /user/face/enabled`（暂停/恢复，需密码确认，暂停时吊销旧会话）；`/profile` 返回 `enabled` |
| `sql/face_consent.sql` / `10-schema.sql` | `face_consent` 加 `enabled` 列 |
| `AccountFaceSettings.vue` | 区分「未录入 / 已开启 / 已暂停」，暂停/恢复按钮（复用 el-dialog） |
| `LoginAuditPage.vue` | 人脸操作页签补 `FACE_PAUSE/FACE_ENABLE` 类型 |

#### 个性化功能 B：仓库共享终端模式

| 文件 | 改动 |
| --- | --- |
| `UserController.java` | 新增 `POST /user/verify-password`（锁屏解锁密码验证） |
| `HomeLayout.vue` | 顶部「当前操作员」标签；空闲 5 分钟自动锁屏 + 密码解锁；「退出登录」 |

#### 个性化功能 C：关键操作二次核验

| 文件 | 改动 |
| --- | --- |
| `UserController.java` | 新增 `POST /user/confirm-operation`（验证密码 + 记录 `SECONDARY_CONFIRM` 审计） |
| `OperationConfirmDialog.vue`（新增） | 通用二次核验弹窗（操作摘要 + 密码确认） |
| `AdjustmentPage.vue` | 创建调整单前二次核验 |
| `UserManagePage.vue` | 修改用户角色前二次核验（替换 `window.confirm`） |
| `StocktakeController.java` | `createManualAdjustment` 改用 `@RequestAttribute userId`（修复 `createdBy` 硬编码为 1） |

#### 个性化功能 D：采集辅助模式

| 文件 | 改动 |
| --- | --- |
| `engine.py` | 新增 `_check_quality`：亮度（灰度均值）过暗 → `FACE_TOO_DARK`、模糊（拉普拉斯方差）→ `FACE_BLURRY`；YuNet 阈值 0.85→0.9；多张脸改选面积最大的一张（修复误检「只能有一张脸」） |
| `FaceServiceClient.java` | 新增 `FACE_TOO_DARK` / `FACE_BLURRY` 错误文案 |
| `FaceCamera.vue` | 大字提示（「请眨一下眼睛」→「请张合嘴巴」）、语音引导（Web Speech API，`voiceEnabled` 可选）、采集进度（N/18） |

**测试**：Python 新增质量检测 3 例，共 23 例全部通过。

#### 个性化功能 E：人脸模块运行看板

| 文件 | 改动 |
| --- | --- |
| `FaceStatsService.java`（新增） | 统计登记覆盖率、待重录列表、近 7 天失败趋势（不返回照片/向量） |
| `FaceAuthController.java` | 新增 `GET /user/face/stats`（ADMIN） |
| `FaceMonitorPage.vue`（新增） | 看板页：服务状态、覆盖率进度条、失败趋势折线图（ECharts）、待重录列表 |
| `menuRoutes.js` / `adminNav.js` / `roles.js` / `router/index.js` | 管理员「人脸看板」菜单与路由 |

#### 数据初始化与修复

- 补建演示账号 `pmc/warehouse/quality/inventory/worker/admin`（密码 `123456`）及各角色关联。
- 执行 `pmc_demo_data.sql` / `quality_inspect_master.sql` / `worker_demo_seed.sql` / `prep_area_seed.sql`，补齐 PMC/仓管/质检/库存/工人演示数据。
- 修复 `pmc_demo_data.sql` 的 uom 计量单位 ID 冲突（`PCS` 统一 9001）。

### 待办

- **代码提交**：本轮（活体检测 + T01/T08/T09 + 收尾点 + 个性化 A~E + 数据脚本）改动尚未提交，需按「人脸模块 / 其他成员(缓存等)改动」分组提交。
- **T02/T03/T04 回归**：登录、录入、注册三处采集入口均已实测通过；摄像头释放（离开采集页关闭摄像头）为纯前端观察项，建议最后统一过一遍。

---

## 2026-12-02

### 已完成

#### T06 后半段：数据清理任务队列（删除账号时人脸服务故障 → 保存任务、恢复后重试）

**目标**：删除账号时人脸识别服务停机，模板清理任务不丢失，服务恢复后自动重试完成。

改动清单：

| 文件 | 改动 |
| --- | --- |
| `mq/FaceCleanupMessage.java`（新增） | 清理任务消息体，只携带定位模板所需最小信息（`userId` + `createdAt` 字符串），账号物理删除后仍可定位模板 |
| `mq/FaceCleanupPublisher.java`（新增） | 投递清理任务到 RabbitMQ（持久化队列，任务不丢失） |
| `mq/FaceCleanupConsumer.java`（新增） | 消费任务调用人脸服务删除；失败抛 `AmqpRejectAndDontRequeueException` 进死信重试队列 |
| `config/RabbitMqConfig.java` | 新增清理队列 + 死信交换机 + 30s TTL 重试队列，失败后 30 秒自动回到主队列重试 |
| `service/face/FaceServiceClient.java` | 新增 `delete(userId, createdAt)` 重载，复用 profileId 计算逻辑 |
| `service/impl/UserServiceImpl.java` | `deleteFaceProfile` 人脸服务故障时投递清理任务；MQ 故障不影响账号删除本身 |

**测试**：新增 `FaceCleanupPublisherTest` / `FaceCleanupConsumerTest` / `UserServiceImplFaceCleanupTest`，扩充 `RabbitMqConfigTest`，共 10 例全部通过。

#### T07：隐私授权记录与存储保护（后端 + 部署）

**目标**：保存授权时间/说明版本/用途及撤回事件，落实向量存储保护与密钥管理，确保接口与日志不泄露敏感信息。

改动清单：

| 文件 | 改动 |
| --- | --- |
| `entity/FaceConsent.java` + `mapper/FaceConsentMapper.java`（新增） | 人脸采集授权记录实体与 Mapper（仅存元数据，不存照片/向量） |
| `service/face/FaceConsentService.java`（新增） | 记录/撤回/查询授权，含隐私说明版本 `1.0` 与用途常量 |
| `controller/FaceAuthController.java` | 录入成功后记录授权、本人撤销/管理员清除后记录撤回；`/profile` 返回登记状态 + 授权版本/时间/撤回状态 |
| `infra/mysql/init/10-schema.sql` + `sql/face_consent.sql` | 新增 `face_consent` 表（授权时间/版本/用途/撤回时间） |
| `face-auth-service/README.md` | 补充「存储保护与密钥管理」：向量目录 0o700、密钥环境变量注入、日志脱敏、账号/实例隔离边界 |

**测试**：新增 `FaceConsentServiceTest`（4 例），更新 `FaceAuthControllerTest`（补授权记录/撤回断言），人脸相关测试共 25 例全部通过。

**日志泄露检查**：Java/Python 侧均无打印采集帧、图像、向量、密码、服务密钥的日志；请求解析失败返回固定提示，不回显敏感内容。

#### 基础设施联调验证（T06/T07 后端侧）

| 项 | 结果 |
| --- | --- |
| Docker 三容器（MySQL/Redis/RabbitMQ） | 全部 `healthy` |
| `face_consent` 表 | 已执行 `sql/face_consent.sql` 建表，结构正确 |
| 人脸服务 `/health` | `ready`，模型 `yunet-2023mar+sface-2021dec` |
| 后端启动 + `/user/face/config` | 启动成功，`enabled=true`，MySQL/Redis/RabbitMQ 均连通 |
| RabbitMQ 清理队列 | `wms.face.cleanup.queue`（durable，指向 DLX）+ `wms.face.cleanup.retry.queue`（30s TTL）+ 两个 topic 交换机均正确声明 |
| 录入 → 授权记录（T07 端到端） | `face_consent` 写入 `consented_at`（10:58:50），人脸服务 `storage.sqlite` 同时存模板（10:58:49），时间一致 |
| 撤销 → 撤回记录（T07 端到端） | `face_consent` 写入 `revoked_at`（11:00:43），人脸服务模板同时删除（11:00:43），时间一致 |

> 注意：宿主机本地 `MySQL8` 服务（`D:\soft\mysql-8.0.46-winx64`）会占用 3306，遮蔽 docker 容器的 3306 映射，导致后端 `Access denied for user 'root'@'localhost'`。验证前需先 `net stop MySQL8`（需管理员权限），再 `docker restart welllog-mysql`。

#### T08：接通真实的人脸审计（后端）

**目标**：登录审计区分登录方式、人脸操作可查询、补齐登记/删除失败事件。

改动清单：

| 文件 | 改动 |
| --- | --- |
| `controller/FaceAuthController.java` | 人脸登录审计 `operationType` 改为 `FACE_LOGIN`（区分密码 `LOGIN`）；enroll/本人撤销/管理员清除补齐失败事件（`FAIL`）审计 |
| `service/AuditService.java` + `impl/AuditServiceImpl.java` | 新增 `listFaceAudit`（查 `objectType=FACE_PROFILE`，按动作/结果筛选）；`listLoginAudit` 增加登录方式 `method` 筛选 |
| `controller/AuditController.java` | 新增 `GET /audit/face/list`；`/audit/login/list` 增加 `method` 参数 |

**事件类型约定**：登录审计 `objectType=LOGIN`，`operationType` 区分 `LOGIN`（密码）/ `FACE_LOGIN`（人脸）；人脸操作审计 `objectType=FACE_PROFILE`，`operationType` 区分 `FACE_ENROLL`（登记/重录）/ `FACE_DELETE`（撤销/清除）。

**测试**：新增 `AuditServiceImplTest`（2 例），更新 `FaceAuthControllerTest`（补失败事件审计断言），人脸相关测试共 28 例全部通过。

#### T09：统一服务状态与部署交付（后端 + 文档）

**目标**：提供人脸服务状态检查接口，修正过时的「转头」描述，补齐启动/健康检查/停机/数据目录说明。

改动清单：

| 文件 | 改动 |
| --- | --- |
| `service/face/FaceServiceClient.java` | 新增 `healthy()` 探测人脸服务 `/health`，任何异常视为不可用 |
| `controller/FaceAuthController.java` | 新增 `GET /user/face/status`，返回 `enabled` / `available` / `checkedAt`，无需登录 |
| `filter/JwtAuthenticationFilter.java` | 白名单放行 `/user/face/status`（登录页/个人中心/管理员共用） |
| `README.md` | 修正「采集正脸和转头画面」「随机转头」等过时描述为单张正脸照片核验 |
| `face-auth-service/README.md` | 补充「健康检查与停机」：`/health`、`Ctrl+C` 停机、数据目录迁移说明 |

**测试**：更新 `FaceAuthControllerTest`（新增 status 可用/不可用两例），人脸相关测试共 30 例全部通过。

#### T05：完善管理员人脸管理（后端）

**目标**：用户列表汇总人脸登记状态、管理员重录要求及处理状态。

改动清单：

| 文件 | 改动 |
| --- | --- |
| `entity/FaceReEnroll.java` + `mapper/FaceReEnrollMapper.java`（新增） | 人脸重录要求实体与 Mapper（PENDING/DONE） |
| `service/face/FaceReEnrollService.java`（新增） | 发起/查询/解除重录要求（每账号最多一条生效要求） |
| `entity/SysUser.java` | 新增非 DB 字段 `faceEnrolled` / `faceUpdatedAt` |
| `service/face/FaceConsentService.java` | 新增 `findByUserIds` 批量查询授权记录 |
| `service/impl/UserServiceImpl.java` | `listUsers` 批量汇总人脸登记状态（避免前端逐个请求人脸服务） |
| `controller/FaceAuthController.java` | 新增 `GET /user/face/reenroll`（本人查询重录要求）、`POST /user/face/admin/{userId}/require-reenroll`（管理员发起）；录入成功后自动解除重录要求 |
| `infra/mysql/init/10-schema.sql` + `sql/face_re_enroll.sql` | 新增 `face_re_enroll` 表 |

**测试**：新增 `FaceReEnrollServiceTest`（3 例），人脸相关测试共 33 例全部通过。

#### T01：注册流程整合人脸录入（后端）

**目标**：分步注册（账号资料 → 人脸设置 → 完成），账号身份由服务端确定，人脸保存失败可重试。

改动清单：

| 文件 | 改动 |
| --- | --- |
| `service/face/RegistrationService.java`（新增） | 提交资料创建账号并发放短期注册凭证（Redis，30 分钟）；采集结果绑定注册账号；查询注册进度 |
| `controller/RegisterController.java`（新增） | `POST /register/initiate`、`POST /register/{id}/face`、`GET /register/{id}`，均无需登录 |
| `filter/JwtAuthenticationFilter.java` | 白名单放行 `/register/**` |

**测试**：新增 `RegistrationServiceTest`（5 例），人脸相关测试共 38 例全部通过。

#### T10：端到端联调验收

已随真实环境验证通过的场景：

| 场景 | 结果 |
| --- | --- |
| 1. 两个账号分别登记并登录 | `face_consent` 各有一条记录（9001/9003），人脸登录成功 |
| 2. 错误人脸不能登录 | `FACE_LOGIN` + `FAIL` 审计（12:01:02） |
| 3. 账号不能查改他人模板 | 普通账号访问 `admin/{id}` 返回 403；管理员返回 200 |
| 4. 注册采集失败可恢复 | `initiate` 返回凭证，重复注册返回 409，不重复建号 |
| 5. 未授权不登记 | `consent=false` 的 enroll 被拒（400） |
| 7. 重录失败/成功 | `FACE_ENROLL` 有 FAIL + SUCCESS 记录 |
| 8. 撤销后不能登录 | `revoked_at` 写入 + `FACE_DELETE` + 后续 `FACE_LOGIN FAIL` |
| 9. 撤销后旧会话失效 | 双浏览器人脸会话撤销后 Redis `face:*` 全部清除 |
| 10. 人脸服务故障时密码登录 | 停机后 `status.available=false`，密码登录仍成功 |
| 11. 清理失败恢复重试 | 停机删除账号 → 入重试队列 → 恢复 30s 后自动完成 |
| 12. 管理员查询人脸审计 | `GET /audit/face/list` 返回 FACE_ENROLL/FACE_DELETE 记录 |

> 场景 6（关闭采集页面释放摄像头）为纯前端观察项。验证期间为 `welllog-demo` 临时追加 `ADMIN` 角色；测试账号 `test-user2`（9003）/`test-user3`（9004）已创建。

> 修复 bug：`FaceConsentService.recordConsent` 重录时 `revoked_at` 未清除（MyBatis-Plus `updateById` 忽略 null 字段），改为字符串列名 `UpdateWrapper` 显式 `SET revoked_at=NULL`。

### 未完成（待办）

- **代码提交**：工作区有大量未提交改动（人脸模块 T01/T05~T10 + 缓存等其他成员改动混杂），需按「人脸模块 / 其他成员改动」分组提交。
- **T02、T04**：纯前端任务（统一采集组件、个人中心展示），后端无配合项。
- **T08/T09 前端部分**：登录审计「登录方式」列/筛选、人脸操作页签；服务状态「重新检查」与管理员检查展示，需前端对接 `GET /audit/face/list`、`method` 参数与 `GET /user/face/status`。
- **任务三（活体检测）**：选做，需算法端提供遮挡/活体检测方案。

---

## 下次继续指南（2026-12-02 收尾快照）

### 代码状态

- **分支**：`feature/async-container`（已合并 `origin/main` 到 `9c26753`）
- **未提交改动**：人脸模块 + 其他成员改动混杂，见 `git status`。人脸模块新增文件清单：`RegisterController` / `FaceConsent` / `FaceReEnroll` / `FaceConsentService` / `FaceReEnrollService` / `RegistrationService` / `FaceCleanupMessage` / `FaceCleanupPublisher` / `FaceCleanupConsumer` / `FaceConsentMapper` / `FaceReEnrollMapper` / `sql/face_consent.sql` / `sql/face_re_enroll.sql` 及各测试。**非人脸**（缓存等）：`service/cache/`、`MasterDataServiceImpl`、`member-b-mq-docker/TECHNICAL-DETAIL.md`（删除）等。

### 数据库变更（已执行）

- 新表 `face_consent`（授权记录）、`face_re_enroll`（重录要求）已建
- 新角色 `ADMIN` 已建，`welllog-demo`（9001）临时追加了 `ADMIN` 角色
- 测试账号：`test-user2`（9003，WAREHOUSE）、`test-user3`（9004，注册创建）

### 环境启动

```powershell
# 0. 停掉宿主机本地 MySQL8（会占用 3306，遮蔽 docker 映射）
net stop MySQL8   # 需管理员权限

# 1. Docker 中间件（infra 目录）
docker compose up -d

# 2. 人脸服务（face-auth-service 目录）
$env:FACE_SERVICE_KEY = "556b2b228b0041fd818bf8ad6f108017b19d21a499fe42a4868558fb5fcbdcd4"
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8091 --no-access-log

# 3. 后端（仓库根目录）
$env:DB_PASSWORD = "root123"; $env:RABBITMQ_PASSWORD = "rabbit123"
$env:WMS_FACE_ENABLED = "true"
$env:FACE_SERVICE_KEY = "556b2b228b0041fd818bf8ad6f108017b19d21a499fe42a4868558fb5fcbdcd4"
./mvnw.cmd spring-boot:run

# 4. 前端（frontend-ai-workbench 目录）
npm run dev
```

### 测试账号

| 账号 | 密码 | userId | 角色 |
| --- | --- | --- | --- |
| `welllog-demo` | `welllog-demo-only` | 9001 | WAREHOUSE + ADMIN |
| `test-user2` | `test1234` | 9003 | WAREHOUSE |

### 验证命令备忘

```powershell
# 查授权记录
docker exec welllog-mysql mysql -uroot -proot123 wms_db -e "SELECT * FROM face_consent;"
# 查人脸会话
docker exec welllog-redis redis-cli KEYS "wms:session:face:*"
# 查人脸审计
docker exec welllog-mysql mysql -uroot -proot123 wms_db -e "SELECT * FROM sys_audit_log WHERE object_type='FACE_PROFILE';"
```

---

## 2026-11-29

### 已完成

#### 1. 环境准备（全部就绪）

| 项 | 状态 |
| --- | --- |
| 中间件（MySQL / Redis / RabbitMQ） | Docker 启动，三容器 `healthy` |
| MySQL 端口映射 | 已修复（重建容器，`127.0.0.1:3306` 连通） |
| face-auth-service | venv + 依赖 + YuNet/SFace 模型权重下载完成，`/health` 返回 `ready` |

- **服务间共享密钥** `FACE_SERVICE_KEY`：`556b2b228b0041fd818bf8ad6f108017b19d21a499fe42a4868558fb5fcbdcd4`（Python 服务与后端需一致）
- **端口**：应用 8088、前端 5173、人脸服务 8091、MySQL 3306、Redis 6379、RabbitMQ 5672/15672

#### 2. T06 核心：会话失效与数据清理（会话失效部分）

**目标**：本人重录/撤销、管理员清除、禁用/删除账号后，旧会话按规则失效。

改动清单：

| 文件 | 改动 |
| --- | --- |
| `service/face/LoginSessionStore.java` | 按用户索引人脸会话（`wms:session:user:face:{id}` 集合）；新增 `revokeAllFaceSessions`（吊销全部人脸会话）、`revokeAllSessions`（吊销全部会话并写 `revokedAt` 时间戳）；`isAllowed` 增加 `userId`+`issuedAt`，用「吊销时间点」拒绝签发时间早于吊销点的旧会话 |
| `filter/JwtAuthenticationFilter.java` | 传入 `userId` 与 `issuedAt` |
| `controller/FaceAuthController.java` | 重录/本人撤销/管理员清除后吊销该账号全部人脸会话；登录时按账号索引 |
| `service/impl/UserServiceImpl.java` | 禁用/删除账号时吊销其全部会话（人脸 + 密码），会话服务故障不影响账号操作 |
| `dashboard/OperationsScreenSocket.java` | 同步传入 `userId` + `issuedAt` |

**测试**：新增 `LoginSessionStoreTest`（5 例），更新 `FaceAuthControllerTest` / `AccountControllerTest` / `OperationsScreenSocketTest`，会话相关单测全部通过。

### 未完成（待办）

- **T06 后半段**：「删除账号时人脸服务故障 → 保存清理任务、恢复后重试」需引入任务队列，尚未实现。
- **T01~T05、T07~T10**：尚未开始（详见 [TASKS.md](TASKS.md)）。
- **端到端联调验证**：T06 会话失效的验收标准（两浏览器登录→撤销→两个旧会话均失效）需启动前后端 + 人脸服务后实测。

### 遗留说明

- 全量测试 153 例中 3 例库存集成测试失败（期望 `onhand_qty=20`，实际 25，因之前演示入库 +5 导致数据漂移），与本次改动无关。库存 `inventory_id=9001` 当前为 25，如需跑通集成测试需重置为 20。

### 启动命令备忘

```powershell
# 1. 人脸服务（face-auth-service 目录）
$env:FACE_SERVICE_KEY = "556b2b228b0041fd818bf8ad6f108017b19d21a499fe42a4868558fb5fcbdcd4"
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8091 --no-access-log

# 2. 后端（仓库根目录）
$env:DB_PASSWORD = "root123"
$env:RABBITMQ_PASSWORD = "rabbit123"
$env:WMS_FACE_ENABLED = "true"
$env:FACE_SERVICE_KEY = "556b2b228b0041fd818bf8ad6f108017b19d21a499fe42a4868558fb5fcbdcd4"
./mvnw.cmd spring-boot:run

# 3. 前端（frontend-ai-workbench 目录）
npm run dev
```

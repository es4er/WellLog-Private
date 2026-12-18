<div align="center">
  <h1>WellLog</h1>
  <p><strong>An Auditable Multi-Agent Platform for Warehouse Operations</strong></p>
  <p>面向制造业仓储流程的可审计多智能体研究原型</p>
  <p>
    <a href="#overview">Overview</a> ·
    <a href="#system-snapshots">Snapshots</a> ·
    <a href="#quick-start">Quick Start</a>
  </p>
</div>

<p align="center">
  <img src="assets/teaser.gif" alt="WellLog multi-agent workflow demo" width="72%">
</p>

<a id="overview"></a>

## Overview

WellLog 探索如何把大模型的任务规划能力引入仓储管理，同时保留业务系统需要的确定性、权限边界与审计证据。用户用自然语言描述目标；总控智能体生成执行计划，领域智能体在受限数据范围内完成真实业务操作，人工审批与步骤日志贯穿全过程。

项目覆盖收货、质检、入库、出库、库存、盘点和移库等流程，并提供 Vue 工作台、Spring Boot 多智能体内核与独立的视觉质检服务。

## Architecture

WellLog 的运行时由 Workflow Graph、显式 AgentMessage、受权限与幂等约束的 Tool Registry、Supervisor/Verifier 以及领域 Agent 适配层组成。确定性库存操作仍由原有 Service 执行，Agent 负责规划、协同和验证。新的图执行入口为 `POST /agent/platform/task/run`，执行状态、消息轨迹与工具目录分别由 `/agent/platform/execution/{id}`、`/messages` 和 `/agent/platform/tools` 查询。

## System Snapshots

<table>
  <tr>
    <td width="50%" align="center"><img src="assets/demo-workbench.png" alt="AI workbench"><br><sub>自然语言任务工作台</sub></td>
    <td width="50%" align="center"><img src="assets/demo-agent-union.png" alt="Agent registry"><br><sub>智能体能力与组织视图</sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="assets/dash-assistant.png" alt="Assistant routing"><br><sub>意图分流与人工确认</sub></td>
    <td width="50%" align="center"><img src="assets/dash-agent-monitor.png" alt="Agent monitor"><br><sub>步骤级执行监控</sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="assets/demo-outbound.png" alt="Outbound workflow"><br><sub>出库协同</sub></td>
    <td width="50%" align="center"><img src="assets/demo-pda-scan.png" alt="PDA picking"><br><sub>PDA 三重校验</sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="assets/demo-inventory-control.png" alt="Inventory control"><br><sub>库存控制</sub></td>
    <td width="50%" align="center"><img src="assets/demo-quality-compare.png" alt="Visual inspection"><br><sub>OpenCV + SSIM 视觉质检</sub></td>
  </tr>
  <tr>
    <td width="50%" align="center"><img src="assets/dash-analytics.png" alt="Operations analytics"><br><sub>运营分析</sub></td>
    <td width="50%" align="center"><img src="assets/dash-trace.png" alt="Batch traceability"><br><sub>批次证据链</sub></td>
  </tr>
</table>

## Implementation

| Component | Stack |
| --- | --- |
| Multi-agent backend | Java 17 · Spring Boot 3.5 · MyBatis-Plus |
| Web workbench | Vue 3 · Vite · Element Plus · ECharts |
| Data layer | MySQL 8 · Redis 7 |
| Planning model | DeepSeek-compatible Chat API |
| Visual inspection | FastAPI · OpenCV · SSIM |

<a id="quick-start"></a>

## Quick Start

需要 JDK 17、Node.js 18、MySQL 8 与 Redis 7。首次开发和团队联调请按 [共享开发环境](infra/README.md) 启动 MySQL、Redis 和 RabbitMQ，初始化 `wms_db` 并验证样例库存。使用已有 WMS 数据库时，在启动后端的环境中配置：

```bash
DEEPSEEK_API_KEY=your-key
DB_PASSWORD=your-password
JWT_SECRET=replace-with-a-random-secret-at-least-32-characters
```

启动后端与前端：

```bash
./mvnw spring-boot:run

cd frontend-ai-workbench
npm install
npm run dev
```

前端默认运行于 `http://127.0.0.1:5173`，后端端口为 `8088`。视觉质检服务可选：

```bash
cd light-inspection-service
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8002
```


## 阶段二人脸登录

人脸登录默认关闭。演示启用后，登录页提供人脸与密码两种入口。用户可在工作台侧栏的账号卡片进入 **人脸设置**，使用现有密码确认身份后录入、重录或撤销人脸。管理员可在 **用户管理 → 人脸** 查看登记状态并清除模板。

1. 按 [共享开发环境](infra/README.md) 启动基础服务并配置后端的数据库和 JWT 环境变量。
2. 生成一个随机的服务间密钥。人脸服务与 Spring Boot 的两个终端使用同一个值。按 [人脸认证服务启动说明](face-auth-service/README.md#windows-启动) 下载权重并启动人脸服务，默认监听 `127.0.0.1:8091`。

   ```powershell
   $env:FACE_SERVICE_KEY = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
   ```

3. 在已配置相同 `FACE_SERVICE_KEY` 的 Spring Boot 终端中启用功能，再启动后端。需要使用其他服务端口时设置 `FACE_SERVICE_URL`。

   ```powershell
   $env:WMS_FACE_ENABLED = 'true'
   .\mvnw.cmd spring-boot:run
   ```

4. 启动工作台并访问 `http://127.0.0.1:5173`。课堂演示可使用共享开发环境里的 `welllog-demo` 账号。在 **人脸设置** 中确认用途与密码，按提示完成眨眼、张嘴活体核验并录入。退出后选择 **人脸登录**，输入同一账号并完成活体核验。最后可撤销人脸登记，再用密码登录验证退出与撤销流程。

### 算法与数据

- 采用 OpenCV Zoo 的 **YuNet 检测 + SFace 特征提取**。它可在 CPU 本地推理，适合演示部署。按输入账号做一对一向量比对。 [OpenCV 人脸检测与识别教程](https://docs.opencv.org/4.x/d0/dd4/tutorial_dnn_face.html)
- 备选方案包括 **InsightFace** 和 **DeepFace**。InsightFace 提供 ArcFace 系列能力，项目预训练权重有使用限制。DeepFace 封装多个检测器和识别模型，具体权重按所选模型核对。 [InsightFace](https://github.com/deepinsight/insightface) · [DeepFace](https://github.com/serengil/deepface)
- 帧仅在本机服务内存中处理。特征向量保存在独立的本地 Qdrant 数据目录中，每套 WMS 实例使用单独的目录。服务端通过 Redis 处理一次性挑战和会话退出。当前通过 MediaPipe FaceMesh 检测眨眼与张嘴动作完成活体核验，再从连续帧中筛选正脸帧做识别。

## 阶段二私有资料问答

在工作台侧栏打开「资料库」，上传个人或已授权的系统资料，索引完成后按范围提问并查看原文引用。按 [资料服务运行说明](knowledge-service/README.md) 启动本地模型和资料服务。使用 Dify 演示时可直接导入 [WellLog 工作流](dify/welllog-private-knowledge.yml)。

## Reproducibility

```bash
./mvnw test
cd frontend-ai-workbench && npm run build
```

仓库已包含多智能体编排、权限分流与编号格式化测试，以及用于复现实验流程的示例 SQL。当前实现是研究与教学原型，不建议未经安全审查直接用于生产环境。

## Evaluation

`eval/benchmark/wms-v1/` 提供 WMS-Eval 场景格式，后端 `com.upc.wms.agent.eval` 按最终状态、安全约束和重复运行稳定性评分。建议在同一数据快照上比较规则工作流、单 Agent、中央式多 Agent 与 Supervisor 多 Agent，并报告成功率、状态准确率、安全违规率、时延及 `pass^k`。

## Citation

若本项目对你的研究或课程有帮助，可引用本仓库：

```bibtex
@software{welllog_multi_agent_platform,
  title  = {WellLog: An Auditable Multi-Agent Platform for Warehouse Operations},
  author = {WellLog Contributors},
  year   = {2026},
  url    = {https://github.com/es4er/WellLog}
}
```

## License

本仓库尚未声明开源许可证，默认保留所有权利。第三方依赖遵循各自许可证。

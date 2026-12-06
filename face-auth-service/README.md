# 人脸认证服务

该服务在本机 CPU 上运行 YuNet 人脸检测和 SFace 特征提取，并用 MediaPipe FaceMesh 做眨眼与张嘴的活体检测。它从一段连续采集的画面中筛选出正脸帧，生成 128 维模板，并按已声明账号进行一对一余弦比对。嵌入式 Qdrant 向量库独立保存每个账号的当前模板和更新时间。采集帧仅在内存中处理。已有模板沿用相同的特征模型，可继续使用（活体检测只强化采集步骤，不改变特征模型）。

- YuNet 2023mar 权重使用 MIT 许可证。[OpenCV Zoo YuNet](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_detection_yunet)
- SFace 2021dec 权重使用 Apache 2.0 许可证。[OpenCV Zoo SFace](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_recognition_sface)
- FaceLandmarker（face_landmarker.task）使用 Apache 2.0 许可证。[MediaPipe FaceLandmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker)
- 依赖 Qdrant 的本地持久化模式，无需额外启动向量数据库进程。[Qdrant Python 客户端](https://pypi.org/project/qdrant-client/1.20.0/)

## Windows 启动

从仓库根目录在 PowerShell 中执行。需要 Python 3.12，并将当前终端中的环境变量 $env:FACE_SERVICE_KEY 设置为与 WellLog 后端相同的至少 32 字符随机密钥。

~~~powershell
Set-Location face-auth-service
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe download_models.py
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8091 --no-access-log
~~~

首次下载共约 43 MB（YuNet 约 0.2 MB、SFace 约 39 MB、FaceLandmarker 约 3.7 MB）。下载脚本从固定的 OpenCV Zoo 提交和 MediaPipe 官方地址取模型并校验 SHA-256。模型下载完成后，推理与向量存取均在本机执行。启动后可在另一终端查看健康状态。

~~~powershell
Invoke-RestMethod http://127.0.0.1:8091/health
~~~

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| FACE_SERVICE_KEY | 必填 | 内部接口共享密钥 |
| FACE_MODEL_DIR | 服务目录下的 models | 权重存放目录 |
| FACE_VECTOR_DIR | 服务目录下的 data/vectors | 私有模板存放目录 |
| FACE_MATCH_THRESHOLD | 0.50 | 演示用余弦相似度阈值，允许 0.36 到 0.90 |

每个模板目录运行一个服务进程。不同环境使用各自的模板目录，并将目录放在有访问权限保护的本地磁盘上。默认配置仅监听回环地址，模板库由独立进程访问。摄像头权限、用户账号绑定、挑战发放和会话由 WellLog 处理。

## 存储保护与密钥管理

- **向量目录权限**：模板向量库由本服务以 `0o700`（仅属主可读写）创建在 `FACE_VECTOR_DIR` 下，其他系统用户无法读取。请将模板目录放置在受访问权限保护的本机磁盘，并同步限制备份副本的读取权限。
- **密钥管理**：服务间共享密钥 `FACE_SERVICE_KEY` 只通过环境变量注入，不写入代码、配置文件或数据库；WellLog 后端与本服务需配置一致。请使用至少 32 字符的随机值，并定期轮换。
- **日志脱敏**：本服务日志只记录操作名与异常类型，不打印采集帧、图像、向量、密码或共享密钥；WellLog 后端对请求解析失败也返回固定提示，避免回显敏感内容。
- **账号隔离**：每个账号的模板以「用户 ID + 创建时间」派生的 ID 独立存储，账号间互不可见、互不覆盖；账号删除后模板按该 ID 清理。
- **实例隔离**：默认仅监听回环地址 `127.0.0.1`，每个模板目录运行一个独立服务进程；不同环境使用各自模板目录，避免跨环境串用。

## 测试与演示边界

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
~~~

录入与登录均要求连续采集一段画面（约 6~30 帧），服务端用 FaceMesh 检测一次眨眼与一次张嘴动作完成活体核验，再从画面中筛选正脸帧做识别。保留图像大小、单人脸、脸部尺寸和正脸姿态检查，以及账号绑定、一次性凭证和请求限流。人脸开关启用后仍可用原有账号密码方式登录。

## 健康检查与停机

- **健康检查**：`GET /health` 返回 `{"status":"ready","model":"yunet-2023mar+sface-2021dec"}`；后端通过 `GET /user/face/status` 统一上报服务可用状态（`enabled` / `available` / `checkedAt`）。
- **停机**：在启动终端按 `Ctrl+C` 优雅停止。向量库采用 Qdrant 本地持久化并即时落盘，停机不会丢失已录入模板。
- **数据目录**：`FACE_MODEL_DIR`（模型权重）与 `FACE_VECTOR_DIR`（模板向量库）默认位于服务目录下，迁移或备份时整体复制目录即可；目录访问权限已限定为属主（`0o700`）。

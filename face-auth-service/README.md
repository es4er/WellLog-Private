# 人脸认证服务

该服务在本机 CPU 上运行 YuNet 人脸检测和 SFace 特征提取。它从一张正脸照片生成 128 维模板，并按已声明账号进行一对一余弦比对。嵌入式 Qdrant 向量库独立保存每个账号的当前模板和更新时间。采集帧仅在内存中处理。已有模板沿用相同的特征模型，可继续使用。

- YuNet 2023mar 权重使用 MIT 许可证。[OpenCV Zoo YuNet](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_detection_yunet)
- SFace 2021dec 权重使用 Apache 2.0 许可证。[OpenCV Zoo SFace](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_recognition_sface)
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

首次下载共约 39 MB。下载脚本从固定的 OpenCV Zoo 提交取模型并校验 SHA-256。模型下载完成后，推理与向量存取均在本机执行。启动后可在另一终端查看健康状态。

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

## 测试与演示边界

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
~~~

录入与登录均只接收一张正脸照片，保留图像大小、单人脸、脸部尺寸和正脸姿态检查，以及账号绑定、一次性凭证和请求限流。单张照片模式不进行转头或活体动作检测，登录页的扫描动画仅用于展示采集与识别状态。人脸开关启用后仍可用原有账号密码方式登录。

# 个人中心接口

个人中心使用当前登录会话，所有角色均可访问，不要求管理员权限。

## GET /user/profile

返回当前账号的 `userId`、`userCode`、`userName`、`phone`、`email`、`deptName`、`userStatus`、`roleNames`、`createdAt`、`lastLoginAt`。返回值沿用 `{ code, message, data }`，不返回密码字段。

## PUT /user/profile

完整提交可编辑字段：`{ "userName": "姓名", "phone": "", "email": "" }`。

- 姓名去除首尾空格后必填，最多 128 字。
- 电话选填，最多 32 字，支持数字、空格和 `+()-`。
- 邮箱选填，最多 128 字，校验基本邮箱格式。
- 电话和邮箱传空字符串或 null 时清空。
- 账号身份仅来自已验证的会话，额外传入的 userId、角色、账号、部门、密码或状态不参与更新。
- 返回与 GET 相同的最新资料。身份失效返回 702；非启用账号返回 403；字段错误返回 400，均沿用项目的业务响应格式。

前端在保存成功后同步会话中的用户信息；旧地址 `/account/face` 跳转至个人中心的人脸设置。
人脸录入继续使用现有 `/user/face/profile` 接口，弹窗保留密码确认、采集同意，改为仅拍摄一张正脸照；关闭弹窗卸载摄像头组件并释放画面。

## 单张正脸采集

- `/user/face/login/challenge` 和 `/user/face/profile/challenge` 返回 `{ challengeId, expiresIn }`，有效期仍为 90 秒；一次性凭证绑定账号、用途和录入会话，不再包含转头方向。
- `/user/face/login` 与 `PUT /user/face/profile` 的 `frames` 数组必须且只能包含一张图像，继续校验大小、人脸数量和正脸姿态。
- 内部 Python 录入、比对接口接收 `{ frames: [base64Jpeg] }`。特征提取模型、向量维度与比对阈值保持一致，已有模板可继续比对。
- 登录预览和识别等待时显示扫描动画；动画只用于展示当前状态，不代表额外的活体检测。单张照片不提供转头动作验证。

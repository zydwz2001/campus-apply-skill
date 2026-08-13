# Campus Apply

校招网申辅助 Skill，普通用户不需要安装 Python、Git、Playwright 或任何依赖。

## 使用方法

1. 下载 [CampusApply.exe](https://github.com/zydwz2001/campus-apply-skill/releases/latest/download/CampusApply.exe)。
2. 把你的简历文件拖到 `CampusApply.exe` 上。
3. 看到“安装完成”后，重启 Agent 软件。
4. 直接说：`投递这个岗位：<岗位链接>`。

也可以双击 `CampusApply.exe` 后选择简历。支持文本型 PDF、DOCX、Markdown、TXT、YAML 和 JSON。

## 它会自动完成什么

- 在本机解析简历并生成私有 `resume.yaml`。
- 安装到 Agent 的用户级 Skill 目录。
- 用户首次说“投递”时，Agent 会自动复核难以确定的简历字段，不需要用户编辑 YAML。
- 使用 Agent 自带的浏览器/电脑操作能力填写网申。
- 登录、验证码、隐私授权和最终提交仍由用户确认。

## 隐私

简历仅写入本机的 `%USERPROFILE%\.agents\skills\campus-apply\data\resume.yaml`，不会上传到本仓库。安装器不会上传附件，Skill 不会点击最终提交。

## 开发者

仓库保留了浏览器适配器、测试和单文件安装器源码。普通用户只需使用 Release 中的 `CampusApply.exe`。

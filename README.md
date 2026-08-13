# Campus Apply

[![Latest release](https://img.shields.io/github/v/release/zydwz2001/campus-apply-skill?style=flat-square)](https://github.com/zydwz2001/campus-apply-skill/releases/latest)
[![Windows installer](https://img.shields.io/github/actions/workflow/status/zydwz2001/campus-apply-skill/windows-installer.yml?branch=main&style=flat-square&label=Windows%20installer)](https://github.com/zydwz2001/campus-apply-skill/actions/workflows/windows-installer.yml)
[![GitHub stars](https://img.shields.io/github/stars/zydwz2001/campus-apply-skill?style=flat-square)](https://github.com/zydwz2001/campus-apply-skill/stargazers)

从一份本地简历开始，帮助你把校招网申填写到最终提交之前。

Local-first Agent Skill for campus recruitment applications on Windows.

[下载最新版 CampusApply.exe](https://github.com/zydwz2001/campus-apply-skill/releases/latest/download/CampusApply.exe)

如果它帮你少填了一次重复网申，欢迎点右上角 **Star**，让更多同学找到它。

## 为什么用它

- **路径短**：下载一个 EXE，选择简历，重启 Agent 后直接发送岗位链接。
- **本地优先**：简历解析、YAML 生成和旧版本备份均在本机完成。
- **边界清楚**：登录、验证码、隐私授权、附件上传和最终提交始终留给用户。
- **公开可审计**：Skill、站点规则、安装器源码和构建流程都保留在公开仓库中。

## 安装与使用

1. 点击 [CampusApply.exe](https://github.com/zydwz2001/campus-apply-skill/releases/latest/download/CampusApply.exe) 直接下载。
2. 双击打开安装器。
3. Windows 首次运行可能显示“未知发布者”。确认下载地址属于本仓库后，点击“更多信息”，再点击“仍要运行”。
4. 在打开的文件窗口中选择自己的简历。支持文本型 PDF、DOCX、Markdown、TXT、YAML 和 JSON。
5. 等待“安装完成”窗口。窗口会列出实际安装到的 Agent；如果已有旧简历，也会提示已在本机备份。

   ![Campus Apply 安装完成窗口](docs/images/install-complete.png)

6. 完全退出并重新打开 Codex、Claude Code 或 WorkBuddy，然后新建一个对话。
7. 直接说：

   ```text
   投递这个岗位：https://招聘网站的岗位链接
   ```

安装器会识别本机已有的 Agent，只写入对应的用户级 Skill 目录；如果没有识别到现有目录，则使用 Codex 的标准用户目录。若当前 Agent 没有可用的浏览器或电脑操作能力，Skill 会说明能力限制，不会要求你在网申过程中临时安装依赖。

## 它会做什么

- 在本机读取简历，生成 Agent 可使用的私有 `resume.yaml`。
- 首次投递前，根据保留的简历原文复核机械解析不确定的字段；不要求用户编辑 YAML。
- 读取当前岗位实际需要的字段，填写姓名、教育、经历、项目等稳定事实。
- 简历只写到年月、而网站强制要求具体日期时，统一选择当月 1 日；原简历已有具体日期时保持原值。
- 将登录、验证码、扫码、隐私授权和主观选择留给用户处理。
- 保留页面上的最终提交按钮，绝不代替用户完成不可撤销的提交。

仓库目前包含 MokaHR、Hotjob、飞书招聘、智业、大疆招聘和 ZYT 等站点的规则或适配器。招聘网站改版后可能需要继续维护，欢迎通过 [Issues](https://github.com/zydwz2001/campus-apply-skill/issues) 反馈可复现的问题。

## 隐私设计

Campus Apply 采用本地优先、最小读取和可撤销的处理方式：

- **本地导入**：安装器本身不发起网络请求。PDF 或 DOCX 的文字提取和 YAML 生成都在当前电脑完成。
- **不进入仓库**：你的简历、生成的 YAML 和本地备份不会上传到 GitHub，也不包含在公开源码或 Release 中。
- **按 Agent 隔离**：只向检测到的 Agent 用户目录写入 Skill；没有检测结果时仅使用 Codex 标准目录。不同 Agent 的数据副本彼此独立。
- **最小化读取**：Skill 只读取当前表单所需的简历字段，不搜索电脑上的其他简历或个人文件。
- **关键操作留给用户**：登录、验证码、隐私协议、附件和最终提交均不自动处理。
- **可追溯与可恢复**：机械解析不确定时会保留提取出的原文供首次复核；再次导入简历前会在本机备份旧 YAML。
- **可彻底移除**：删除对应的 `campus-apply` Skill 文件夹即可同时移除 Skill、私有 YAML 和它的本地备份。

不同 Agent 的模型服务和招聘网站仍可能在实际使用时处理你主动填写或允许读取的内容；请同时遵循所用 Agent 与目标招聘网站的隐私政策。

### 本地存储位置

| Agent | 用户级目录 |
| --- | --- |
| Codex | `%USERPROFILE%\.agents\skills\campus-apply` |
| Claude Code | `%USERPROFILE%\.claude\skills\campus-apply` |
| WorkBuddy | `%USERPROFILE%\.workbuddy\skills\campus-apply` |

WorkBuddy 需要使用支持 `SKILL.md`/Agent Skills 的版本；安装完成窗口显示的 Agent 列表是本次实际写入结果。

## 更新简历

重新双击 `CampusApply.exe` 并选择新简历即可。安装器会先把现有 `resume.yaml` 复制到各 Agent 目录下的 `data/backups/`，再写入新版本。

## 校验下载文件

每个 Release 同时提供 `CampusApply.exe.sha256`。可用下面的命令核对下载文件是否完整：

```powershell
Get-FileHash .\CampusApply.exe -Algorithm SHA256
```

## 开发者

仓库保留 Skill、站点规则、浏览器适配器、测试与 Windows 单文件安装器源码。Release 中的 EXE 由公开 GitHub Actions 工作流构建。

欢迎提交 Issue 或 Pull Request。请勿在日志、截图、测试文件或提交记录中包含真实简历、联系方式、Cookie、Token 与网申账号信息。

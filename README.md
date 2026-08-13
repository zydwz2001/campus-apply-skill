# Campus Apply Skill

一个可本地运行的校园招聘申请辅助 Skill：读取用户自己的结构化简历库，识别网申字段，填写可验证的稳定信息，并在最终提交前停下。

这个公开仓库不包含任何真实简历、联系方式、附件、登录会话或历史投递报告。每位用户都需要在本地导入自己的简历库，生成被 Git 忽略的 `data/resume.yaml`。

## 能做什么

- 扫描招聘页面和已支持的动态控件。
- 按简历路径填写基本信息、教育、实习、项目、奖项和作品集等内容。
- 为每个 Codex 对话隔离浏览器 profile 和运行报告。
- 对写入结果进行可见值复核，并报告未解决项。

它不会绕过登录、验证码或隐私授权，不会自动上传附件，不会自动点击最终提交。

## 安装

需要 Python 3.10+ 和 Chrome 或 Edge。

```powershell
git clone https://github.com/zydwz2001/campus-apply-skill.git
Set-Location campus-apply-skill

py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

macOS/Linux 可将后续示例中的 `.\.venv\Scripts\python.exe` 换成 `.venv/bin/python`。如果本机没有 Chrome/Edge，再运行：

```powershell
.\.venv\Scripts\python.exe -m playwright install chromium
```

## 导入你自己的简历库

结构化的 YAML/JSON 文件，以及内含 `yaml`/`json` 代码块或 YAML front matter 的 Markdown 文件，可以直接导入：

```powershell
.\.venv\Scripts\python.exe resume_tool.py import "D:\private\my-resume.yaml"
.\.venv\Scripts\python.exe resume_tool.py check
```

导入结果默认写入 `data/resume.yaml`。该路径已在 `.gitignore` 中强制排除。如果你只想从空白模板开始：

```powershell
.\.venv\Scripts\python.exe resume_tool.py init
```

普通的自由文本 Markdown/PDF/DOCX 无法在不臆测的情况下确定性转换。在 Codex 中可以明确指定你的本地简历库路径，请 `campus-apply` 按 `data/resume.example.yaml` 映射并保存。Skill 只应读取你指定的文件，缺少字段保持为空，不得臆造。

## 运行

首次建议只扫描：

```powershell
.\.venv\Scripts\python.exe direct_apply.py "https://example.com/job" --session-id "company-role"
```

明确确认后填写稳定字段：

```powershell
.\.venv\Scripts\python.exe direct_apply.py "https://example.com/job" --session-id "company-role" --fill-confirmed
```

在 Codex 对话中通常不需要 `--session-id`；程序会使用 `CODEX_THREAD_ID` 隔离会话。在 Codex 外运行时，请为每个投递使用不同且稳定的 `--session-id`。

## 不会进入仓库的内容

- `data/resume.yaml` 和 `data/source/`
- `.chrome-profile*/` 中的登录会话
- `reports/`、`logs/`和本地运行历史
- PDF/DOC/DOCX 简历、作品集附件和录屏
- `.env`、密钥、凭证和本机路径

更完整的操作边界见 [SKILL.md](SKILL.md)，跨站工作流见 [SOP.md](SOP.md)，本地数据规则见 [data/README.md](data/README.md)。

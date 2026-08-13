import calendar
import hashlib
import json
import os
import re
import signal
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import yaml
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from platform_adapters import FeishuAdapter, HotjobAdapter, ZhiyeAdapter


APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
PROFILE_ROOT = Path(os.environ.get("CAA_PROFILE_ROOT", APP_DIR / ".chrome-profiles")).expanduser()
DEFAULT_RESUME = DATA_DIR / "resume.yaml"
DEFAULT_PDF = DATA_DIR / "current_resume.pdf"
BROWSER_SESSION_FILENAME = ".caa-browser-session.json"


def available_loopback_port(seed=""):
    """Choose a free localhost port from a session-specific deterministic range."""
    digest = hashlib.sha256(str(seed or "campus-apply").encode("utf-8")).hexdigest()
    first_port = 20000 + (int(digest[:8], 16) % 40000)
    for offset in range(256):
        port = 20000 + ((first_port - 20000 + offset) % 40000)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as candidate:
            try:
                candidate.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("无法为受控 Chrome 找到空闲的本机调试端口。")


def ensure_loopback_proxy_bypass():
    """Keep local CDP traffic out of user-configured HTTP/SOCKS proxies."""
    required = ["localhost", "127.0.0.1", "::1"]
    for variable in ("NO_PROXY", "no_proxy"):
        current = str(os.environ.get(variable) or "")
        entries = [item.strip() for item in current.split(",") if item.strip()]
        normalized = {item.lower() for item in entries}
        for host in required:
            if host.lower() not in normalized:
                entries.append(host)
        os.environ[variable] = ",".join(entries)


def find_browser_executable():
    """Return an installed Chrome-compatible browser without assuming one OS."""
    configured = str(os.environ.get("CAA_CHROME_PATH") or "").strip()
    candidates = [Path(configured).expanduser()] if configured else []

    if os.name == "nt":
        for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = str(os.environ.get(variable) or "").strip()
            if not base:
                continue
            root = Path(base)
            candidates.extend(
                [
                    root / "Google/Chrome/Application/chrome.exe",
                    root / "Microsoft/Edge/Application/msedge.exe",
                    root / "Chromium/Application/chrome.exe",
                ]
            )
    elif sys.platform == "darwin":
        candidates.extend(
            [
                Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            ]
        )
    else:
        candidates.extend(
            [
                Path("/usr/bin/google-chrome"),
                Path("/usr/bin/google-chrome-stable"),
                Path("/usr/bin/chromium"),
                Path("/usr/bin/chromium-browser"),
                Path("/usr/bin/microsoft-edge"),
            ]
        )

    for candidate in candidates:
        if candidate and candidate.is_file():
            return candidate

    for command in (
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "chrome",
        "msedge",
    ):
        resolved = shutil.which(command)
        if resolved:
            return Path(resolved)
    return None


# Kept for compatibility with the existing optional DOM tests. Runtime launch
# uses find_browser_executable() so the value is not tied to one operating system.
SYSTEM_CHROME = find_browser_executable() or Path("__browser_not_found__")


FIELD_RULES = [
    ("basic.name", ["姓名", "真实姓名", "中文名", "name"]),
    ("basic.english_name", ["英文名", "english name"]),
    ("basic.gender", ["性别", "gender"]),
    ("basic.birth_date", ["生日", "出生日期", "出生年月", "birth"]),
    ("basic.phone", ["手机", "手机号", "手机号码", "请输入手机号", "移动电话", "电话", "联系方式", "联系电话", "phone", "mobile", "tel"]),
    ("basic.email", ["邮箱", "电子邮件", "email", "e-mail"]),
    ("basic.current_country", ["当前所在国家", "所在国家", "国家", "国别", "country"]),
    ("basic.current_city", ["现居", "当前城市", "所在城市", "居住地", "所在地"]),
    ("basic.nationality", ["国籍", "nationality"]),
    ("basic.native_place", ["籍贯", "native place"]),
    ("basic.gaokao_origin", ["高考生源地", "生源地"]),
    ("basic.ethnicity", ["民族"]),
    ("basic.political_status", ["政治面貌"]),
    ("basic.id_number", ["身份证", "证件号", "身份证号", "id number", "identity"]),
    ("basic.student_id", ["学号", "student id"]),
    ("basic.height", ["身高"]),
    ("basic.weight", ["体重"]),
    ("basic.wechat", ["微信", "wechat"]),
    ("basic.address", ["地址", "通讯地址", "联系地址"]),
    ("basic.graduation_date", ["预计毕业", "毕业时间", "毕业日期", "graduation"]),
    ("basic.available_date", ["预计入职", "到岗", "可入职", "入职时间"]),
    ("basic.internship_duration", ["可实习时长", "实习时长", "实习周期", "每周实习"]),
    ("basic.hobbies", ["爱好", "兴趣爱好", "hobby"]),
    ("basic.health_status", ["健康状况", "健康状态"]),
    ("emergency_contact.name", ["紧急联系人"]),
    ("emergency_contact.phone", ["紧急联系电话", "紧急联系人电话", "紧急联系方式"]),
    ("preferences.source", ["招聘信息来源", "信息来源", "获知渠道", "申请来源", "从何处获知", "从哪些渠道了解到", "了解到该岗位招聘信息", "source"]),
    ("preferences.accept_city_adjustment", ["城市调剂", "地点调剂", "是否接受调剂", "是否接受意向城市调剂"]),
    ("preferences.accept_role_adjustment", ["岗位调剂", "职位调剂", "是否接受岗位调剂"]),
    ("preferences.target_role", ["应聘岗位", "申请岗位", "投递岗位", "职位名称", "岗位名称", "job title"]),
    ("preferences.expected_salary", ["期望薪资", "薪资要求"]),
    ("preferences.available_date", ["到岗", "可入职", "入职时间"]),
    ("education.0.school", ["学校", "院校", "毕业院校", "就读学校", "school", "university"]),
    ("education.0.degree", ["学历", "学位", "degree"]),
    ("education.0.college", ["院系", "学院", "college"]),
    ("education.0.major", ["专业", "major"]),
    ("education.0.start_date", ["入学时间", "入学日期", "教育开始", "start date"]),
    ("education.0.end_date", ["毕业时间", "毕业日期", "教育结束", "end date"]),
    ("education.0.education_type", ["学历类型"]),
    ("education.0.training_type", ["学习形式", "培养方式", "培养类型"]),
    ("education.0.gpa", ["gpa", "绩点"]),
    ("education.0.rank", ["排名", "成绩排名", "rank"]),
    ("education.0.lab", ["实验室", "课题组", "是否有实验室经历", "实验室经历"]),
    ("internships.0.company", ["公司", "实习公司", "工作单位", "company"]),
    ("internships.0.title", ["职位", "职务", "岗位", "title", "position"]),
    ("internships.0.project_name", ["项目名称", "工作项目"]),
    ("internships.0.description", ["工作内容", "工作职责", "职责描述", "实习内容", "工作描述"]),
    ("projects.0.name", ["项目名称", "project name"]),
    ("projects.0.role", ["项目角色", "担任角色", "role"]),
    ("projects.0.link", ["项目链接", "项目地址", "项目网址", "project link", "project url"]),
    ("projects.0.description", ["项目描述", "项目内容", "项目职责"]),
    ("awards.0.name", ["获奖", "奖项", "荣誉", "奖励名称", "award", "honor"]),
    ("awards.0.date", ["获奖时间", "奖励时间"]),
    ("languages.cet4", ["cet-4", "cet4", "大学英语四级", "英语四级", "四级"]),
    ("languages.cet6", ["cet-6", "cet6", "大学英语六级", "英语六级", "六级"]),
    ("languages.ielts", ["ielts", "雅思"]),
    ("language_summary", ["语言证书及成绩", "语言能力", "外语能力"]),
    ("portfolio.link", ["作品集", "作品链接", "作品集链接", "portfolio"]),
    ("portfolio.description", ["作品描述", "作品介绍", "作品集描述", "portfolio description"]),
    ("links.github", ["github"]),
    ("links.linkedin", ["linkedin"]),
    ("links.personal_site", ["个人网站", "个人主页", "website", "site"]),
    ("product_self_evaluation", ["个人总结", "自我评价", "个人介绍", "补充信息", "summary", "自我介绍"]),
]


FINAL_SUBMIT_RE = re.compile(r"(最终提交|确认投递|立即投递|提交申请|提交|投递$|submit)", re.I)
APPLY_RE = re.compile(
    r"(申请职位|申请岗位|立即申请|立刻申请|马上申请|开始申请|去申请|我要申请|"
    r"投递职位|立即投递|立刻投递|马上投递|投递|投简历|apply now|apply)",
    re.I,
)
LOGIN_RE = re.compile(r"(登录|登陆|验证码|扫码|短信验证|sign in|login|captcha)", re.I)


def default_pdf_path():
    return str(DEFAULT_PDF.resolve()) if DEFAULT_PDF.exists() else ""


def default_resume_path():
    return str(DEFAULT_RESUME.resolve())


def resolve_session_identity(session_id=None):
    candidates = [
        ("argument", session_id),
        ("CAA_SESSION_ID", os.environ.get("CAA_SESSION_ID")),
        ("CODEX_THREAD_ID", os.environ.get("CODEX_THREAD_ID")),
    ]
    for source, value in candidates:
        value = str(value or "").strip()
        if value:
            return value, source
    return "local-default", "fallback"


def session_key(session_id):
    value = str(session_id or "local-default").strip() or "local-default"
    prefix = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("._-")[:24].rstrip("._-") or "session"
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def session_profile_dir(session_id=None, profile_root=None):
    resolved_id, _source = resolve_session_identity(session_id)
    root = Path(profile_root or os.environ.get("CAA_PROFILE_ROOT") or PROFILE_ROOT).expanduser()
    return (root / session_key(resolved_id)).resolve()


def normalize(text):
    return re.sub(r"\s+", " ", str(text or "")).replace("：", "").replace(":", "").strip().lower()


def full_date_with_first_day(value):
    """Return YYYY-MM-DD, defaulting a missing source day to the first of the month."""
    match = re.fullmatch(
        r"\s*(\d{4})\s*(?:年|[-./])\s*(\d{1,2})(?:\s*月)?"
        r"(?:\s*(?:[-./]\s*)?(\d{1,2})\s*日?)?\s*",
        str(value or ""),
    )
    if not match:
        return ""
    year = int(match.group(1))
    month = int(match.group(2))
    day = int(match.group(3)) if match.group(3) else 1
    if not 1 <= month <= 12 or not 1 <= day <= calendar.monthrange(year, month)[1]:
        return ""
    return f"{year:04d}-{month:02d}-{day:02d}"


def get_path(data, path):
    current = data
    for part in path.split("."):
        if isinstance(current, list):
            if not part.isdigit() or int(part) >= len(current):
                return None
            current = current[int(part)]
        elif isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


def value_to_string(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "\n".join(value_to_string(item) for item in value if value_to_string(item))
    if isinstance(value, dict):
        return " / ".join(value_to_string(item) for item in value.values() if value_to_string(item))
    return str(value).strip()


def load_resume(path):
    target = Path(path or DEFAULT_RESUME).expanduser()
    if not target.exists():
        raise RuntimeError(
            f"没有找到本地简历库：{target}。"
            "请先运行 `python resume_tool.py import <你的 YAML/JSON/Markdown 路径>`，"
            "或运行 `python resume_tool.py init` 创建空白模板。"
        )
    with target.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise RuntimeError(f"简历库顶层必须是 YAML 对象：{target}")
    return data


class BrowserAgent:
    def __init__(self, log, one_pass=True, profile_dir=None, headless=None, session_id=None):
        self.log = log
        self.one_pass = bool(one_pass)
        self.session_id, self.session_source = resolve_session_identity(session_id)
        self.session_key = session_key(self.session_id)
        self.profile_dir = (
            Path(profile_dir).expanduser().resolve()
            if profile_dir
            else session_profile_dir(self.session_id)
        )
        if headless is None:
            headless = os.environ.get("CAA_HEADLESS", "").strip().lower() in {"1", "true", "yes"}
        self.headless = bool(headless)
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.browser_process = None
        self.browser_pid = None
        self.browser_started_at = None
        self.connection_mode = ""
        self.recovery_seconds = 0.0
        self.last_connection_error = ""
        self.last_plan = []
        self.section_expansion_failures = []
        self.section_reconciliation_failures = []

    def is_open(self):
        return bool(self.context and self.page)

    def _safe_mouse_click(self, x, y, *, min_y=8):
        page = self._require_page()
        viewport = page.viewport_size or {"width": 1440, "height": 960}
        if x is None or y is None:
            return False
        x = float(x)
        y = float(y)
        if x < 0 or y < min_y or x > viewport["width"] or y > viewport["height"]:
            self.log(f"跳过异常点击坐标：({x:.1f}, {y:.1f})，避免误触浏览器/系统菜单。")
            return False
        page.mouse.click(x, y)
        return True

    @property
    def session_path(self):
        return self.profile_dir / BROWSER_SESSION_FILENAME

    def _read_session(self):
        try:
            data = json.loads(self.session_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {}
        if str(Path(data.get("profileDir") or "").expanduser().resolve()) != str(self.profile_dir):
            return {}
        if data.get("sessionKey") and data.get("sessionKey") != self.session_key:
            return {}
        return data

    def _write_session(self, data):
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        data["sessionKey"] = self.session_key
        data["profileDir"] = str(self.profile_dir)
        temporary = self.session_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.session_path)

    def _remove_session_file(self):
        try:
            self.session_path.unlink()
        except FileNotFoundError:
            pass

    @staticmethod
    def _pid_alive(pid):
        if os.name == "nt":
            try:
                import ctypes

                process_query_limited_information = 0x1000
                handle = ctypes.windll.kernel32.OpenProcess(
                    process_query_limited_information,
                    False,
                    int(pid),
                )
                if not handle:
                    return False
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            except (OSError, TypeError, ValueError):
                return False
        try:
            os.kill(int(pid), 0)
            return True
        except (ProcessLookupError, PermissionError, TypeError, ValueError):
            return False

    @staticmethod
    def _endpoint_ready(endpoint, timeout=0.5):
        try:
            with urllib.request.urlopen(f"{endpoint}/json/version", timeout=timeout) as response:
                return response.status == 200
        except Exception:
            return False

    def _profile_process_pids(self):
        token = f"--user-data-dir={self.profile_dir}"
        try:
            if os.name == "nt":
                environment = dict(os.environ)
                environment["CAA_PROFILE_PROCESS_TOKEN"] = token
                output = subprocess.check_output(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-NonInteractive",
                        "-Command",
                        (
                            "$token = $env:CAA_PROFILE_PROCESS_TOKEN; "
                            "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | "
                            "Where-Object { $_.CommandLine -and $_.CommandLine.Contains($token) } | "
                            "ForEach-Object { $_.ProcessId }"
                        ),
                    ],
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=environment,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:
                output = subprocess.check_output(["ps", "-axo", "pid=,command="], text=True)
        except Exception:
            return []
        pids = []
        for line in output.splitlines():
            line = line.strip()
            try:
                if os.name == "nt":
                    pid = int(line)
                else:
                    if token not in line:
                        continue
                    pid = int(line.split(None, 1)[0])
            except (ValueError, IndexError):
                continue
            if pid != os.getpid():
                pids.append(pid)
        return sorted(set(pids))

    def _terminate_profile_processes(self, timeout=4):
        pids = self._profile_process_pids()
        for pid in pids:
            try:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                else:
                    os.kill(pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError, OSError):
                pass
        deadline = time.time() + timeout
        while time.time() < deadline:
            alive = [pid for pid in pids if self._pid_alive(pid)]
            if not alive:
                break
            time.sleep(0.1)
        return len(pids)

    def _start_playwright(self):
        if not self.playwright:
            ensure_loopback_proxy_bypass()
            self.playwright = sync_playwright().start()

    def _select_page(self):
        pages = [page for context in self.browser.contexts for page in context.pages]
        usable = [
            page for page in pages
            if page.url not in {"about:blank", "chrome://new-tab-page/", "chrome://newtab/"}
        ]
        self.context = self.browser.contexts[0] if self.browser.contexts else None
        if not self.context:
            raise RuntimeError("CDP 已连接，但没有可用的浏览器上下文。")
        self.page = usable[-1] if usable else (pages[-1] if pages else self.context.new_page())

    def _attach_session(self, session, mode="reconnected"):
        endpoint = session.get("endpoint") or ""
        if not endpoint:
            return False
        for readiness_attempt in range(3):
            if self._endpoint_ready(endpoint):
                break
            if readiness_attempt < 2:
                time.sleep(0.2)
        else:
            return False
        self._start_playwright()
        try:
            self.browser = self.playwright.chromium.connect_over_cdp(endpoint, timeout=8000)
            self._select_page()
        except Exception as error:
            self.last_connection_error = str(error)
            self.detach()
            return False
        self.last_connection_error = ""
        self.browser_pid = int(session.get("pid") or 0) or None
        self.browser_started_at = float(session.get("startedAt") or time.time())
        self.connection_mode = mode
        if mode == "launched":
            self.log(f"已启动可重连的受控 Chrome：{endpoint}")
        else:
            self.log(f"已通过本机 CDP 重连受控 Chrome：{endpoint}")
        return True

    def _launch_session(self):
        existing = self._profile_process_pids()
        if existing:
            raise RuntimeError(
                "检测到该专用 profile 已被不可重连的旧 Chrome 占用。"
                "请先确认页面状态，再使用 --fresh-browser 重启受控会话；不会使用系统鼠标强行接管。"
            )
        self._start_playwright()
        executable = find_browser_executable() or Path(self.playwright.chromium.executable_path)
        if not executable.exists():
            raise RuntimeError(
                "没有找到可用于 CDP 会话的 Chrome/Chromium。"
                "请安装 Chrome，或设置 CAA_CHROME_PATH 指向浏览器可执行文件。"
            )
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        base_command = [
            str(executable),
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={self.profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            "--window-size=1440,960",
        ]
        if self.headless:
            base_command.extend(["--headless=new", "--disable-gpu"])
        base_command.append("about:blank")
        process = None
        port = None
        endpoint = ""
        attempt_exits = []
        for attempt in range(2):
            port = available_loopback_port(f"{self.session_key}:{attempt}")
            endpoint = f"http://127.0.0.1:{port}"
            command = [
                base_command[0],
                f"--remote-debugging-port={port}",
                *base_command[1:],
            ]
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self.browser_process = process
            deadline = time.time() + 12
            exited_at = None
            endpoint_ready_since = None
            endpoint_stable = False
            while time.time() < deadline:
                if process.poll() is not None and exited_at is None:
                    # Chrome may hand the launch to another process and let the
                    # original executable exit cleanly. Windows commonly needs
                    # a longer handoff window when several isolated profiles
                    # start together.
                    exited_at = time.time()
                if self._endpoint_ready(endpoint):
                    endpoint_ready_since = endpoint_ready_since or time.monotonic()
                    if time.monotonic() - endpoint_ready_since >= 0.75:
                        endpoint_stable = True
                        break
                else:
                    endpoint_ready_since = None
                exit_handoff_seconds = 8 if os.name == "nt" else 2
                if exited_at and time.time() - exited_at >= exit_handoff_seconds:
                    break
                time.sleep(0.15)
            if endpoint_stable:
                break
            attempt_exits.append(process.poll())
            try:
                process.terminate()
                process.wait(timeout=3)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                pass
            self.browser_process = None
            endpoint = ""
            port = None
            if attempt == 0:
                self._terminate_profile_processes(timeout=2)
                time.sleep(0.75)
        if not endpoint or not endpoint_stable:
            self.browser_process = None
            raise RuntimeError(
                f"受控 Chrome 已启动，但本机 CDP 端口未就绪（attemptExits={attempt_exits}）。"
            )
        profile_pids = self._profile_process_pids()
        browser_pid = (
            process.pid
            if self._pid_alive(process.pid)
            else (profile_pids[0] if profile_pids else process.pid)
        )
        started_at = time.time()
        session = {
            "version": 2,
            "pid": browser_pid,
            "port": port,
            "endpoint": endpoint,
            "profileDir": str(self.profile_dir),
            "sessionKey": self.session_key,
            "startedAt": started_at,
        }
        self._write_session(session)
        attached = self._attach_session(session, mode="launched")
        if not attached and self._endpoint_ready(endpoint):
            time.sleep(0.5)
            attached = self._attach_session(session, mode="launched")
        if not attached:
            detail = f"（{self.last_connection_error}）" if self.last_connection_error else ""
            self._terminate_profile_processes()
            self._remove_session_file()
            raise RuntimeError(f"受控 Chrome 已启动，但 Playwright 无法通过 CDP 连接。{detail}")

    def connect(self):
        if self.is_open():
            return self.connection_mode or "connected"
        recovery_started = time.monotonic()
        session = self._read_session()
        if session and self._attach_session(session):
            return self.connection_mode
        if session:
            self.recovery_seconds += time.monotonic() - recovery_started
            endpoint = session.get("endpoint") or ""
            endpoint_ready = bool(endpoint and self._endpoint_ready(endpoint))
            profile_processes = self._profile_process_pids()
            if endpoint_ready or profile_processes:
                detail = f"（{self.last_connection_error}）" if self.last_connection_error else ""
                raise RuntimeError(
                    "受控 Chrome 仍在运行，但本次 Playwright 重连失败；"
                    "已保留会话记录和页面，不会删除元数据或启动第二个浏览器。"
                    f"{detail}"
                )
            self._remove_session_file()
            self.log("旧 CDP 会话记录已失效，准备创建新的受控会话。")
        self._launch_session()
        return self.connection_mode

    def session_info(self):
        session = self._read_session()
        endpoint = session.get("endpoint")
        pid = self.browser_pid or session.get("pid")
        profile_processes = self._profile_process_pids()
        endpoint_ready = self._endpoint_ready(endpoint) if endpoint else False
        return {
            "sessionKey": self.session_key,
            "sessionSource": self.session_source,
            "isolated": self.session_source != "fallback",
            "connected": self.is_open(),
            "mode": self.connection_mode,
            "pid": pid,
            "pidAlive": self._pid_alive(pid) if pid else False,
            "endpoint": endpoint,
            "endpointReady": endpoint_ready,
            "profileDir": str(self.profile_dir),
            "startedAt": self.browser_started_at or session.get("startedAt"),
            "lastJobUrl": session.get("jobUrl"),
            "profileProcesses": profile_processes,
            "legacyUnattachable": bool(profile_processes and not endpoint_ready),
        }

    def _remember_job(self, job_url):
        session = self._read_session()
        if not session:
            return
        session["jobUrl"] = str(job_url or "")
        session["lastUrl"] = self.page.url if self.page else ""
        self._write_session(session)

    @staticmethod
    def _job_key(url):
        hotjob_key = HotjobAdapter.job_key(url)
        if hotjob_key:
            return hotjob_key
        parsed = urllib.parse.urlparse(str(url or ""))
        combined = f"{parsed.path}#{parsed.fragment}"
        for pattern in [r"/job/([^/?#]+)", r"/position/([^/?#]+)"]:
            match = re.search(pattern, combined, re.I)
            if match:
                return (parsed.hostname or "", match.group(1))
        query = urllib.parse.parse_qs(parsed.query)
        for key in ["jobAdId", "jobId", "positionId"]:
            if query.get(key):
                return (parsed.hostname or "", query[key][0])
        return (parsed.hostname or "", "")

    @classmethod
    def _same_job_target(cls, first, second):
        first_host, first_id = cls._job_key(first)
        second_host, second_id = cls._job_key(second)
        if first_host != second_host:
            return False
        if first_id and second_id:
            return first_id == second_id
        return True

    def open_job(self, url):
        if not url:
            raise RuntimeError("请先填写岗位链接。")
        self.connect()
        if self.page.url and self.page.url not in {"about:blank", "chrome://new-tab-page/"}:
            try:
                state = self.page_state()
            except Exception:
                state = {}
            remembered_job = self._read_session().get("jobUrl")
            same_job = not remembered_job or self._same_job_target(remembered_job, url)
            if state and self._looks_like_application(state) and same_job:
                if HotjobAdapter.is_resume_page(state.get("url", "")):
                    self.log("命中 Hotjob 简历页快速通道：复用当前页面、登录会话和已有内容。")
                else:
                    self.log("检测到当前标签页已经是申请表，复用当前页面并保留已有内容。")
                self._remember_job(url)
                return {"status": "ready", **state}
            if state and self._looks_like_application(state) and not same_job:
                self.log("当前申请表属于另一岗位，将按本次明确 URL 打开新岗位；不会清理其他浏览器 profile。")
            if state and self._looks_like_login(state):
                self.log("检测到当前标签页仍在登录/验证页面，保留现场等待人工完成。")
                return {"status": "need_login", **state}
        self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
        self._remember_job(url)
        self.log(f"已打开岗位链接：{url}")
        return self.continue_after_login()

    def continue_after_login(self):
        self._require_page()
        self.log("正在检查登录状态、当前页面和申请入口...")
        # Browser launch is initialization, not a user checkpoint.  A job page
        # may require more than one safe entry click (or open a popup) before it
        # reaches the real login UI or form, so advance through a bounded chain.
        for attempt in range(3):
            self._dismiss_cookies()
            state = self.page_state()
            if self._looks_like_login(state):
                self.log("已进入登录/验证页面。请在浏览器里手动完成登录/验证，然后在对话里告诉 Codex 已完成。")
                return {"status": "need_login", **state}
            if self._looks_like_application(state):
                self.log("已进入申请表/简历页。附件上传已跳过，直接扫描可填写字段。")
                return {"status": "ready", **state}

            job_detail = self._looks_like_job_detail(state)
            if job_detail:
                self.log("当前是岗位详情页，继续进入申请流程。")
            clicked = self._click_apply_button(allow_ambiguous=job_detail)
            if not clicked:
                self.log(
                    "未找到可安全验证的申请/投递入口，或入口点击后页面没有任何可见变化；"
                    "已保留当前页面并停止自动推进。"
                )
                return {"status": "entry_blocked", **state}
            self.log(f"申请入口第 {attempt + 1} 步已产生可见页面变化，继续检查下一状态。")

        state = self.page_state()
        if self._looks_like_login(state):
            return {"status": "need_login", **state}
        if self._looks_like_application(state):
            return {"status": "ready", **state}
        self.log("申请入口连续推进 3 步后仍未到达登录/验证页或申请表，已保留现场供定点诊断。")
        return {"status": "entry_blocked", **state}

    def upload_pdf(self, pdf_path):
        # Kept as a compatibility method for older callers. This workflow is
        # intentionally attachment-free: do not open a file picker, click an
        # upload trigger, or set files on a file input.
        self.log("已跳过简历上传；本流程不上传任何附件，继续扫描可用字段。")
        return {"uploaded": False, "skipped": True, "reason": "attachment_upload_disabled"}

    def scan_plan(self, resume_path):
        self._require_page()
        self.wait_for_application_ready()
        resume = load_resume(resume_path)
        self.log("正在扫描当前页面字段。")
        self.log("正在扫描当前页面的输入框、文本框、下拉框和文件控件...")
        fields = self.page.evaluate(SCAN_FIELDS_JS)
        plan = self._build_plan(fields, resume)
        self.last_plan = plan
        fillable = len([item for item in plan if item["action"] == "fill"])
        review = len([item for item in plan if item["action"] != "fill"])
        self.log(f"已扫描字段：共 {len(plan)} 项，可自动填写 {fillable} 项，需人工检查 {review} 项。")
        if not plan:
            self.log("没有扫描到可填写控件。可能还没进入申请表、表单在 iframe 里，或网站使用了复杂自定义组件。")
        return {"fields": fields, "plan": plan}

    def wait_for_application_ready(self, timeout=15000):
        page = self._require_page()
        if self._is_hotjob_page():
            try:
                HotjobAdapter.wait_ready(page, timeout=timeout)
                return
            except PlaywrightTimeoutError:
                self.log("Hotjob 简历表单未在时限内达到稳定状态，继续按当前可见字段扫描。")
                return
        try:
            page.wait_for_function(
                """
() => {
  const text = document.body?.innerText || '';
  const controls = document.querySelectorAll('input:not([type=hidden]), textarea, select').length;
  return controls >= 10 && /(姓名|手机号码|手机号|邮箱|个人信息|教育背景|教育经历)/.test(text);
}
""",
                timeout=timeout,
            )
            page.evaluate(
                """() => new Promise(resolve => requestAnimationFrame(
  () => requestAnimationFrame(() => resolve(true))
))"""
            )
        except PlaywrightTimeoutError:
            self.log("申请表关键字段仍未完全加载，继续按当前页面扫描；如果字段为空，需要刷新/重跑。")

    def expand_sections(
        self,
        education_count=1,
        internship_count=0,
        work_count=0,
        project_count=0,
        award_count=0,
        campus_count=0,
        language_count=0,
        self_evaluation_count=0,
        portfolio_count=0,
    ):
        self._require_page()
        self.section_expansion_failures = []
        targets = [
            (["教育背景", "教育经历"], max(1, int(education_count or 1)), True),
            (["实习经历"], max(0, int(internship_count or 0)), False),
            (["工作经历"], max(0, int(work_count or 0)), False),
            (["项目经历", "项目经验"], max(0, int(project_count or 0)), False),
            (["获奖", "获奖经历", "奖项荣誉"], max(0, int(award_count or 0)), False),
            (["校内职务", "在校职务", "校园经历", "在校经历", "学生工作", "社团经历"], max(0, int(campus_count or 0)), False),
            (["语言能力"], max(0, int(language_count or 0)), False),
            (["自我评价"], max(0, int(self_evaluation_count or 0)), False),
            (["作品", "作品集"], max(0, int(portfolio_count or 0)), False),
        ]
        expanded = []
        for labels, target_count, assume_one_when_present in targets:
            mokahr_gate = ""
            if self._is_mokahr_page() and "实习经历" in labels and target_count:
                mokahr_gate = "是否有实习经历"
            elif self._is_mokahr_page() and labels == ["工作经历"] and target_count:
                mokahr_gate = "是否有工作经历"
            if mokahr_gate and not self._ensure_mokahr_experience_enabled(mokahr_gate):
                self.log(f"{mokahr_gate} 未能确认选择为“是”，停止新增对应经历，避免复制空门禁模块。")
                self.section_expansion_failures.append({
                    "section": labels[0],
                    "reason": f"未能确认{mokahr_gate}=是",
                })
                continue
            done = 0
            used_label = labels[0]
            for label in labels:
                has_section = self._has_section(label)
                current = self._count_section_entries(label)
                if current == 0 and assume_one_when_present and has_section:
                    current = 1
                if current == 0 and not has_section:
                    continue
                if current >= target_count:
                    self.log(f"{label} 当前约 {current} 段，目标 {target_count} 段，无需新增。")
                    used_label = label
                    break
                max_attempts = min(max(0, target_count - current), 8)
                attempts = 0
                batch_attempted = False
                while current < target_count and attempts < max_attempts:
                    attempts += 1
                    previous_count = current
                    clicked = self._click_add_section(label)
                    if not clicked:
                        self.log(f"没有找到可确认点击的“添加{label}”按钮，停止新增。")
                        self.section_expansion_failures.append({
                            "section": label,
                            "reason": "没有找到可确认点击的添加按钮",
                        })
                        break
                    if mokahr_gate:
                        if not self._ensure_mokahr_experience_enabled(mokahr_gate):
                            self.log(f"新增后未能确认“{mokahr_gate}=是”，停止继续添加。")
                            self.section_expansion_failures.append({
                                "section": label,
                                "reason": f"新增后未能确认{mokahr_gate}=是",
                            })
                            break
                    verified_count = self._wait_for_section_count_increase(label, current)
                    if verified_count <= current:
                        self.log(
                            f"已点击“添加{label}”，但页面段数仍为 {current}；"
                            "本次点击记为未验证并停止，避免报告虚假成功。"
                        )
                        self.section_expansion_failures.append({
                            "section": label,
                            "reason": f"点击后页面段数未从 {current} 增加",
                        })
                        break
                    added_now = min(verified_count - current, target_count - current)
                    current = verified_count
                    used_label = label
                    done += added_now
                    self.log(f"已验证{label}新增 {added_now} 段，页面当前约 {current} 段。")
                    if (
                        not batch_attempted
                        and self._is_hotjob_page()
                        and HotjobAdapter.supports_batch_add(label)
                        and verified_count == previous_count + 1
                        and current < target_count
                    ):
                        batch_attempted = True
                        remaining = min(target_count - current, max_attempts - attempts)
                        batch_clicked = 0
                        for _ in range(remaining):
                            if not self._click_add_section(label):
                                break
                            attempts += 1
                            batch_clicked += 1
                        if batch_clicked:
                            expected = min(target_count, current + batch_clicked)
                            final_count = self._wait_for_section_count_at_least(label, expected)
                            batch_added = min(max(0, final_count - current), target_count - current)
                            done += batch_added
                            current = final_count
                            if final_count >= expected:
                                self.log(
                                    f"已批量点击并验证{label}新增 {batch_added} 段，"
                                    f"页面当前约 {current} 段。"
                                )
                            else:
                                self.log(
                                    f"{label}批量新增后的可见段数为 {final_count}，"
                                    f"低于预期 {expected}；后续改回逐次验证。"
                                )
                if (
                    current < target_count
                    and attempts >= max_attempts
                    and not any(item.get("section") == label for item in self.section_expansion_failures)
                ):
                    self.section_expansion_failures.append({
                        "section": label,
                        "reason": (
                            f"已达到安全点击上限，但页面段数仅为 {current}，"
                            f"目标为 {target_count}"
                        ),
                    })
                # labels are aliases for the same section, not independent sections.
                # Once one alias matches, never try a second alias after a click or a verified no-op.
                used_label = label
                break
            if done:
                expanded.append({"section": used_label, "added": done, "verified": True})
                self.log(f"已添加并验证{used_label}：{done} 段。")
        if not expanded:
            self.log("没有新增重复经历模块。")
        else:
            self.log("已按目标段数展开重复模块，接下来会重新扫描页面字段。")
        return expanded

    def reconcile_excess_sections(self, target_counts):
        """Remove only verified blank/duplicate trailing zhiye cards."""
        self._require_page()
        self.section_reconciliation_failures = []
        if not self._is_zhiye_page():
            return []
        specs = [
            ("教育经历", int(target_counts.get("education", 0) or 0)),
            ("实习经历", int(target_counts.get("internships", 0) or 0)),
            ("工作经历", int(target_counts.get("work", 0) or 0)),
            ("项目经历", int(target_counts.get("projects", 0) or 0)),
            ("获奖", int(target_counts.get("awards", 0) or 0)),
        ]
        reconciled = []
        for label, target in specs:
            if target <= 0 or not self._has_section(label):
                continue
            current = self._count_section_entries(label)
            removed = 0
            while current > target and removed < 8:
                try:
                    candidate = ZhiyeAdapter.mark_safe_excess_delete(
                        self.page, label, target
                    )
                except PlaywrightError as error:
                    candidate = {"removable": False, "reason": str(error)}
                if not isinstance(candidate, dict) or not candidate.get("removable"):
                    self.section_reconciliation_failures.append({
                        "section": label,
                        "reason": (
                            (candidate or {}).get("reason")
                            or f"页面有 {current - target} 张多余卡片，未确认可安全删除"
                        ),
                    })
                    break
                previous = current
                try:
                    self.page.locator('[data-caa-zhiye-delete="target"]').first.click(timeout=4000)
                except PlaywrightError:
                    self.section_reconciliation_failures.append({
                        "section": label,
                        "reason": "已确认多余卡片可清理，但删除按钮点击失败",
                    })
                    break
                current = self._wait_for_section_count_decrease(label, previous)
                if current >= previous:
                    self.section_reconciliation_failures.append({
                        "section": label,
                        "reason": f"点击删除后页面段数未从 {previous} 减少",
                    })
                    break
                removed += previous - current
                self.log(
                    f"已验证清理{label}多余卡片 {previous - current} 段；"
                    f"页面当前 {current} 段。"
                )
            if removed:
                reconciled.append({"section": label, "removed": removed, "verified": True})
        return reconciled

    def _click_add_section(self, label):
        """Find an add control safely, then click it through Playwright as a real UI action."""
        if self._is_zhiye_page():
            try:
                candidate = ZhiyeAdapter.mark_add_control(self.page, label)
            except PlaywrightError:
                candidate = {}
            if isinstance(candidate, dict) and candidate.get("found"):
                try:
                    self.page.locator('[data-caa-zhiye-add="target"]').first.click(timeout=4000)
                    return True
                except PlaywrightError:
                    return False
        if self._is_hotjob_page():
            try:
                candidate = HotjobAdapter.mark_add_control(self.page, label)
            except PlaywrightError:
                candidate = {}
            if isinstance(candidate, dict) and candidate.get("found"):
                try:
                    self.page.locator('[data-caa-hotjob-add="target"]').first.click(timeout=4000)
                    return True
                except PlaywrightError:
                    return False
        try:
            candidate = self.page.evaluate(FIND_ADD_SECTION_JS, label)
        except PlaywrightError:
            return False
        if not isinstance(candidate, dict) or not candidate.get("found") or not candidate.get("id"):
            return False
        locator = self.page.locator(f'[data-caa-add-target="{candidate["id"]}"]').first
        try:
            if not locator.count():
                return False
            locator.click(timeout=4000)
            return True
        except PlaywrightError:
            return False

    def _wait_for_section_count_increase(self, label, previous_count, timeout=7000):
        deadline = time.time() + max(0, timeout) / 1000
        latest = previous_count
        interval = 0.1 if self._is_hotjob_page() else 0.35
        while time.time() < deadline:
            time.sleep(interval)
            latest = self._count_section_entries(label)
            if latest > previous_count:
                return latest
        return latest

    def _wait_for_section_count_at_least(self, label, target_count, timeout=7000):
        deadline = time.time() + max(0, timeout) / 1000
        latest = self._count_section_entries(label)
        interval = 0.1 if self._is_hotjob_page() else 0.35
        while time.time() < deadline and latest < target_count:
            time.sleep(interval)
            latest = self._count_section_entries(label)
        return latest

    def _wait_for_section_count_decrease(self, label, previous_count, timeout=7000):
        deadline = time.time() + max(0, timeout) / 1000
        latest = previous_count
        while time.time() < deadline:
            time.sleep(0.2)
            latest = self._count_section_entries(label)
            if latest < previous_count:
                return latest
        return latest

    def _ensure_mokahr_experience_enabled(self, title):
        fields = self._mokahr_field_locators_by_title(title)
        if not fields:
            return True
        self._fill_mokahr_all_selects_by_title(title, "是", ["是", "有", title.replace("是否有", "有")])
        time.sleep(0.35)
        fields = self._mokahr_field_locators_by_title(title)
        if not fields:
            return False
        return all(self._mokahr_value_matches(self._mokahr_field_text(field), "是", "是") for field in fields)

    def _has_section(self, label):
        if not self.page:
            return False
        if self._is_zhiye_page():
            try:
                return ZhiyeAdapter.has_section(self.page, label)
            except PlaywrightError:
                pass
        if self._is_hotjob_page():
            try:
                return HotjobAdapter.has_section(self.page, label)
            except PlaywrightError:
                pass
        try:
            return bool(self.page.evaluate(HAS_SECTION_JS, label))
        except PlaywrightError:
            return False

    def _count_section_entries(self, label):
        if self._is_zhiye_page():
            try:
                count = ZhiyeAdapter.count_section_entries(self.page, label)
                if count is not None:
                    return count
            except PlaywrightError:
                pass
        if self._is_hotjob_page():
            try:
                count = HotjobAdapter.count_section_entries(self.page, label)
                if count is not None:
                    return count
            except PlaywrightError:
                pass
        try:
            return int(self.page.evaluate(COUNT_SECTION_ENTRIES_JS, label) or 0)
        except PlaywrightError:
            return 0

    def internships_fallback_to_work(self):
        """Use work cards for internships only when no internship section exists."""
        return (
            (self._has_section("工作经历") or self._has_section("工作经验"))
            and not (self._has_section("实习经历") or self._has_section("实习经验"))
        )

    def section_diagnostics(self, target_counts):
        rows = []
        specs = [
            ("education", "教育经历", ["教育背景", "教育经历"], int(target_counts.get("education", 0) or 0), True),
            ("internships", "实习经历", ["实习经历", "实习经验"], int(target_counts.get("internships", 0) or 0), False),
            ("work", "工作经历", ["工作经历", "工作经验"], int(target_counts.get("work", 0) or 0), False),
            ("projects", "项目经历", ["项目经历", "项目经验"], int(target_counts.get("projects", 0) or 0), False),
            ("awards", "获奖", ["获奖", "获奖经历", "奖项荣誉"], int(target_counts.get("awards", 0) or 0), False),
            ("languages", "语言能力", ["语言能力"], int(target_counts.get("languages", 0) or 0), False),
            ("self_evaluation", "自我评价", ["自我评价"], int(target_counts.get("self_evaluation", 0) or 0), False),
            ("portfolio", "作品", ["作品", "作品集"], int(target_counts.get("portfolio", 0) or 0), False),
        ]
        platform_snapshot = {}
        if self._is_zhiye_page():
            try:
                platform_snapshot = ZhiyeAdapter.section_snapshot(
                    self.page,
                    [label for _, _, labels, _, _ in specs for label in labels],
                )
            except PlaywrightError:
                platform_snapshot = {}
        elif self._is_hotjob_page():
            try:
                platform_snapshot = HotjobAdapter.section_snapshot(
                    self.page,
                    [label for _, _, labels, _, _ in specs for label in labels],
                )
            except PlaywrightError:
                platform_snapshot = {}
        for key, title, labels, target, assume_one_when_present in specs:
            matched_label = ""
            current = 0
            has_section = False
            for label in labels:
                snapshot_item = platform_snapshot.get(label)
                if snapshot_item is not None:
                    label_exists = bool(snapshot_item.get("matched"))
                    label_count = int(snapshot_item.get("count") or 0)
                else:
                    label_exists = self._has_section(label)
                    label_count = self._count_section_entries(label) if label_exists else 0
                if not label_exists:
                    continue
                has_section = True
                matched_label = label
                current = label_count
                if current == 0 and assume_one_when_present:
                    current = 1
                break
            needed = max(0, target - current)
            note = ""
            if key == "internships" and target and not has_section:
                note = (
                    "页面未识别到明确的实习经历/实习经验 section；"
                    "若存在工作经历 section，将按顺序 fallback 到工作经历"
                )
            elif key == "work":
                if self.internships_fallback_to_work() and int(target_counts.get("internships", 0) or 0):
                    fallback_target = max(target, int(target_counts.get("internships", 0) or 0))
                    target = fallback_target
                    needed = max(0, fallback_target - current)
                    note = "页面无实习经历 section，将按顺序使用工作经历承载实习记录"
                else:
                    note = "工作经历默认不使用实习或校园经历自动填充"
            elif key == "education" and target and not has_section:
                note = "未识别到教育经历 section，需要人工检查页面结构"
            if has_section and target >= 0 and current > target and key in {
                "education", "internships", "work", "projects", "awards"
            }:
                excess_note = (
                    f"页面比简历目标多 {current - target} 段；"
                    "仅可删除已确认空白或完全重复的解析卡片"
                )
                note = "；".join(part for part in [note, excess_note] if part)
            rows.append({
                "key": key,
                "title": title,
                "matchedLabel": matched_label,
                "target": target,
                "current": current,
                "needed": needed,
                "hasSection": has_section,
                "note": note,
            })
        return rows

    def fill_plan(self, plan):
        self._require_page()
        self._dismiss_cookies()
        selected = [item for item in (plan or self.last_plan) if item.get("action") == "fill" and item.get("value")]
        if not selected:
            self.log("填写计划里没有可自动填写的字段。请先扫描页面，并检查是否需要人工处理。")
            return {"filled": 0, "failed": []}
        if self._is_dji_page():
            return self._fill_dji_plan(selected)
        self.log(f"准备填写 {len(selected)} 个已确认字段。")
        # Internship descriptions are high-risk free text.  They must not be
        # mixed into a page-wide batch: repeated cards on several ATS pages
        # re-render or inherit values after another card changes.  Fill them
        # one at a time and verify the visible value and card identity.
        strict_description_items = [
            item for item in selected
            if self._is_internship_description_item(item)
            and not self._is_hotjob_page()
        ]
        strict_description_ids = {id(item) for item in strict_description_items}
        mouse_items = [
            item for item in selected
            if id(item) not in strict_description_ids and self._needs_mouse_fill(item)
        ]
        js_items = [
            item for item in selected
            if id(item) not in strict_description_ids and item not in mouse_items
        ]
        result = self._fill_js_items(js_items) if js_items else {"filled": 0, "failed": []}
        if self._is_hotjob_page() and result.get("failed"):
            self.log("Hotjob 普通字段批量写入出现失败，停止本轮控件广填；保存后审计将列出未验证项。")
            return result
        strict_result = self._fill_internship_descriptions(strict_description_items)
        result["filled"] = int(result.get("filled", 0)) + strict_result["filled"]
        result["failed"] = (result.get("failed") or []) + strict_result["failed"]
        # DJI custom selects can re-render the form and invalidate data-caa-id markers.
        # Fill native text/textarea controls first, then operate the custom widgets.
        mouse_result = self._fill_mouse_items(mouse_items)
        result["filled"] = int(result.get("filled", 0)) + mouse_result["filled"]
        result["failed"] = (result.get("failed") or []) + mouse_result["failed"]
        if self._is_feishu_page():
            result = self._verify_feishu_fill_result(selected, retry_failed=True)
        elif self._is_zhiye_page():
            result = self._verify_zhiye_fill_result(selected, retry_failed=True)
        elif self._is_mokahr_page():
            result = self._verify_mokahr_fill_result(selected, retry_failed=True)
        self.log(f"已填写 {result.get('filled', 0)} 项；失败/需人工 {len(result.get('failed', []))} 项。")
        for item in (result.get("failed") or [])[:12]:
            self.log(f"- 未填写：{item.get('label', item.get('id', '未知字段'))}；原因：{item.get('reason', '未知')}")
        return result

    def _verify_feishu_fill_result(self, selected, retry_failed=False):
        """Count only values retained by the live Feishu form.

        Feishu controls are React-controlled and repeated cards may re-render
        after a single input event.  A successful DOM setter call is therefore
        only an attempted write.  Re-scan the page, relocate every plan item by
        its card-aware identity, and use the adapter's visible-value audit as
        the source of truth.  One targeted retry is allowed for ordinary text
        controls; custom widgets keep their own verified handlers.
        """
        self._wait_for_page_stable_after_rerender()
        self._relocate_plan_for_audit(selected)
        audit = FeishuAdapter.audit(self.page, selected)
        failed_items = list(audit.get("mismatched") or []) + list(audit.get("unverified") or [])

        if retry_failed and failed_items:
            failed_paths = {item.get("path") for item in failed_items if item.get("path")}
            retry_items = [
                item for item in selected
                if item.get("path") in failed_paths
                and not item.get("manual")
                and not self._needs_mouse_fill(item)
                and item.get("type") in {"input", "text", "textarea", "email", "tel", "search"}
                and not self._is_internship_description_item(item)
            ]
            if retry_items:
                self.log(f"飞书写后读回发现 {len(failed_items)} 项未保留；仅重试 {len(retry_items)} 个普通字段。")
                self._fill_js_items_one_by_one(retry_items)
                self._wait_for_page_stable_after_rerender()
                self._relocate_plan_for_audit(selected)
                audit = FeishuAdapter.audit(self.page, selected)
                failed_items = list(audit.get("mismatched") or []) + list(audit.get("unverified") or [])

        return {
            "filled": len(audit.get("correctlyFilled") or []),
            "failed": failed_items,
            "verification": audit,
        }

    def _verify_zhiye_fill_result(self, selected, retry_failed=False):
        """Count only values retained in their exact zhiye record cards."""
        self._wait_for_page_stable_after_rerender()
        self._relocate_plan_for_audit(selected)
        audit = ZhiyeAdapter.audit(self.page, selected)
        failed_items = list(audit.get("mismatched") or []) + list(audit.get("unverified") or [])

        if retry_failed and failed_items:
            failed_keys = {
                item.get("locatorKey") or item.get("path")
                for item in failed_items
                if item.get("locatorKey") or item.get("path")
            }
            retry_items = [
                item for item in selected
                if (item.get("locatorKey") or item.get("path")) in failed_keys
            ]
            if retry_items:
                self.log(
                    f"智业写后读回发现 {len(failed_items)} 项未保留；"
                    f"仅定点重试 {len(retry_items)} 项。"
                )
                strict_items = [
                    item for item in retry_items
                    if self._is_internship_description_item(item)
                ]
                mouse_items = [
                    item for item in retry_items
                    if item not in strict_items and self._needs_mouse_fill(item)
                ]
                js_items = [
                    item for item in retry_items
                    if item not in strict_items and item not in mouse_items
                ]
                self._fill_js_items_one_by_one(js_items)
                self._fill_internship_descriptions(strict_items)
                self._fill_mouse_items(mouse_items)
                self._wait_for_page_stable_after_rerender()
                self._relocate_plan_for_audit(selected)
                audit = ZhiyeAdapter.audit(self.page, selected)
                failed_items = list(audit.get("mismatched") or []) + list(audit.get("unverified") or [])

        return {
            "filled": len(audit.get("correctlyFilled") or []),
            "failed": failed_items,
            "verification": audit,
        }

    def _verify_mokahr_fill_result(self, selected, retry_failed=False):
        """Count only values retained inside the exact Mokahr field wrapper."""
        self._wait_for_page_stable_after_rerender()
        self._relocate_plan_for_audit(selected)
        audit = self._audit_mokahr_plan(selected)
        failed_items = list(audit.get("mismatched") or []) + list(audit.get("unverified") or [])

        if retry_failed and failed_items:
            retry_items = self._items_for_audit_failures(selected, failed_items)
            if retry_items:
                self.log(
                    f"Mokahr 写后读回发现 {len(failed_items)} 项未保留；"
                    f"仅定点重试 {len(retry_items)} 项。"
                )
                self._targeted_fill(retry_items)
                self._wait_for_page_stable_after_rerender()
                self._relocate_plan_for_audit(selected)
                audit = self._audit_mokahr_plan(selected)
                failed_items = list(audit.get("mismatched") or []) + list(audit.get("unverified") or [])

        return {
            "filled": len(audit.get("correctlyFilled") or []),
            "failed": failed_items,
            "verification": audit,
        }

    @staticmethod
    def _items_for_audit_failures(plan, failed_items):
        failed_keys = {
            item.get("locatorKey") or item.get("path")
            for item in failed_items
            if item.get("locatorKey") or item.get("path")
        }
        return [
            item for item in plan or []
            if item.get("action") == "fill"
            and item.get("value")
            and (item.get("locatorKey") or item.get("path")) in failed_keys
        ]

    def _targeted_fill(self, items):
        """Retry only the audited failures, preserving high-risk card handling."""
        strict_items = [item for item in items if self._is_internship_description_item(item)]
        mouse_items = [
            item for item in items
            if item not in strict_items and self._needs_mouse_fill(item)
        ]
        js_items = [
            item for item in items
            if item not in strict_items and item not in mouse_items
        ]
        result = self._fill_js_items_one_by_one(js_items)
        strict_result = self._fill_internship_descriptions(strict_items)
        mouse_result = self._fill_mouse_items(mouse_items)
        return {
            "filled": sum(int(part.get("filled", 0)) for part in [result, strict_result, mouse_result]),
            "failed": sum((list(part.get("failed") or []) for part in [result, strict_result, mouse_result]), []),
        }

    def repair_failed_fields(self, plan, audit):
        """Perform one bounded repair pass for exact failures from a live audit."""
        if not audit or audit.get("auditAvailable") is False:
            return {"attempted": 0, "filled": 0, "failed": []}
        failed_items = list(audit.get("mismatched") or []) + list(audit.get("unverified") or [])
        selected = self._items_for_audit_failures(plan, failed_items)
        if not selected:
            return {"attempted": 0, "filled": 0, "failed": []}
        self.log(f"质量门仅修复 {len(selected)} 个写后失败字段，不重复整页广填。")
        result = self._targeted_fill(selected)
        result["attempted"] = len(selected)
        return result

    @staticmethod
    def _is_internship_description_item(item):
        path = str(item.get("path") or "")
        return bool(re.fullmatch(r"internships\.\d+\.description", path))

    def _fill_internship_descriptions(self, items):
        """Fill internship descriptions one card at a time with exact read-back.

        A generic ``filled`` counter is not proof for controlled textareas.  A
        successful run must show the exact YAML text in the live textarea.  If
        the page exposes company/title controls in the same card, those are
        checked too so a DOM-order shift cannot silently write one internship
        into another card.
        """
        filled = 0
        failed = []
        for item in items:
            if not self._refresh_item_locator(item):
                failed.append({
                    "id": item.get("id"),
                    "label": item.get("displayLabel") or item.get("label"),
                    "reason": "实习描述控件无法按原卡片重新定位",
                })
                continue
            try:
                result = self.page.evaluate(FILL_FIELDS_JS, [item])
            except PlaywrightError as error:
                failed.append({
                    "id": item.get("id"),
                    "label": item.get("displayLabel") or item.get("label"),
                    "reason": f"实习描述写入异常：{error}",
                })
                continue
            if result.get("failed"):
                failed.extend(result["failed"])
                continue
            # Give a controlled React/Vue textarea one render turn before the
            # read-back; this catches values that visually appear then revert.
            time.sleep(0.15)
            verification = self.page.evaluate(
                VERIFY_INTERNSHIP_DESCRIPTION_JS,
                {
                    "id": item.get("id"),
                    "expected": item.get("value") or "",
                    "identity": item.get("recordIdentity") or {},
                },
            )
            if not verification.get("ok"):
                failed.append({
                    "id": item.get("id"),
                    "label": item.get("displayLabel") or item.get("label"),
                    "reason": verification.get("reason") or "实习描述写入后与 YAML 不一致",
                    "actual": verification.get("actual", ""),
                    "path": item.get("path") or "",
                })
                continue
            filled += 1
        return {"filled": filled, "failed": failed}

    def save_form(self):
        """Perform one explicit platform save when a verified adapter supports it."""
        self._require_page()
        if self._is_feishu_page():
            return FeishuAdapter.save(self.page)
        if not self._is_hotjob_page():
            return {
                "attempted": False,
                "saved": None,
                "reason": "当前平台没有已验证的统一保存适配器；未点击任何可能的提交按钮",
            }
        result = HotjobAdapter.save(self.page)
        if result.get("saved"):
            self.log("Hotjob 已执行一次显式保存，并观察到本次保存成功状态。")
        else:
            self.log(f"Hotjob 保存未验证：{result.get('reason', '未知原因')}。")
        return result

    def final_audit(self, plan, target_counts=None):
        """Run one read-only live-page audit after filling/saving."""
        self._require_page()
        state = self.page_state()
        audit_available = True
        if self._is_zhiye_page():
            self._wait_for_page_stable_after_rerender()
            self._relocate_plan_for_audit(plan)
            audit = ZhiyeAdapter.audit(self.page, plan)
        elif self._is_hotjob_page():
            self._relocate_plan_for_audit(plan)
            audit = HotjobAdapter.audit(self.page, plan)
        elif self._is_feishu_page():
            self._wait_for_page_stable_after_rerender()
            self._relocate_plan_for_audit(plan)
            audit = FeishuAdapter.audit(self.page, plan)
        elif self._is_mokahr_page():
            self._wait_for_page_stable_after_rerender()
            self._relocate_plan_for_audit(plan)
            audit = self._audit_mokahr_plan(plan)
        else:
            audit_available = False
            fill_count = len([
                item for item in (plan or [])
                if item.get("action") == "fill" and item.get("value")
            ])
            audit = {
                "correctlyFilled": [],
                "mismatched": [],
                "unverified": ([{
                    "label": "页面值审计",
                    "path": "",
                    "reason": f"当前平台没有专用写后可见值审计器；{fill_count} 个计划字段未逐项复核",
                }] if fill_count else []),
                "requiredEmpty": None,
                "privacyChecked": None,
                "finalSubmitVisible": None,
                "finalSubmitLabels": [],
                "attachmentCount": state.get("fileCount", 0),
            }
        audit["url"] = state.get("url", "")
        audit["title"] = state.get("title", "")
        audit["controlCount"] = state.get("controlCount", 0)
        audit["fileInputCount"] = state.get("fileCount", 0)
        audit["sectionDiagnostics"] = self.section_diagnostics(target_counts or {})
        audit["finalSubmissionClicked"] = False
        audit["auditAvailable"] = audit_available
        self.log(
            "已完成一次写后只读审计："
            f"可见值匹配 {len(audit.get('correctlyFilled') or [])} 项，"
            f"不一致 {len(audit.get('mismatched') or [])} 项，"
            f"无法复核 {len(audit.get('unverified') or [])} 项。"
        )
        return audit

    def _audit_mokahr_plan(self, plan):
        """Audit Mokahr values by stable field title and repeated occurrence."""
        correctly_filled = []
        mismatched = []
        unverified = []
        required_empty = []
        title_occurrences = {}
        selected = [
            item for item in plan or []
            if item.get("action") == "fill" and item.get("value")
        ]
        for item in selected:
            title = (
                item.get("mokahrTitle")
                or item.get("displayLabel")
                or item.get("primaryLabel")
                or item.get("label")
                or ""
            )
            occurrence_key = (title, item.get("type") or "")
            fallback_index = title_occurrences.get(occurrence_key, 0)
            title_occurrences[occurrence_key] = fallback_index + 1
            card_index = item.get("cardIndex")
            index = int(card_index) if card_index is not None else fallback_index
            fields = self._mokahr_field_locators_by_title(title) if title else []
            failure_base = {
                "label": title or item.get("path") or "未识别字段",
                "path": item.get("path") or "",
                "locatorKey": item.get("locatorKey") or "",
            }
            if index >= len(fields):
                unverified.append({
                    **failure_base,
                    "reason": "Mokahr 写后未能按字段标题和卡片序号重新定位控件",
                })
                continue
            actual = self._mokahr_field_text(fields[index])
            if item.get("required") and not normalize(actual):
                required_empty.append(title or item.get("path") or "未识别字段")
            expected = str(item.get("value") or "")
            date_match = re.search(r"(\d{4})\D+(\d{1,2})", expected)
            date_ok = False
            if date_match:
                actual_numbers = [int(part) for part in re.findall(r"\d{1,4}", actual)]
                date_ok = int(date_match.group(1)) in actual_numbers and int(date_match.group(2)) in actual_numbers
            if date_ok or self._mokahr_value_matches(actual, expected, expected):
                correctly_filled.append({**failure_base, "actual": actual})
            else:
                mismatched.append({
                    **failure_base,
                    "expected": expected,
                    "actual": actual,
                    "reason": "Mokahr 写后可见值与简历来源不一致",
                })
        try:
            evidence = self.page.evaluate(
                """
() => {
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const clean = text => String(text || '').replace(/\\s+/g, ' ').trim();
  const submitLabels = Array.from(document.querySelectorAll('button,[role=button],input[type=submit]'))
    .filter(visible)
    .map(el => clean(el.innerText || el.textContent || el.value || ''))
    .filter(text => /^(提交|确认提交|投递|申请职位|立即申请)$/.test(text));
  const privacy = Array.from(document.querySelectorAll('input[type=checkbox]')).filter(el => {
    const owner = el.closest('label,.form-item,[class*="field"],[class*="item"]') || el.parentElement;
    return /隐私|声明|协议|承诺|同意/.test(clean(owner?.innerText || owner?.textContent || ''));
  });
  return {
    finalSubmitVisible: submitLabels.length > 0,
    finalSubmitLabels: submitLabels,
    privacyChecked: privacy.length ? privacy.every(el => el.checked) : null
  };
}
"""
            )
        except PlaywrightError:
            evidence = {"finalSubmitVisible": None, "finalSubmitLabels": [], "privacyChecked": None}
        return {
            "correctlyFilled": correctly_filled,
            "mismatched": mismatched,
            "unverified": unverified,
            "requiredEmpty": list(dict.fromkeys(required_empty)),
            "privacyChecked": evidence.get("privacyChecked"),
            "finalSubmitVisible": evidence.get("finalSubmitVisible"),
            "finalSubmitLabels": evidence.get("finalSubmitLabels") or [],
            "attachmentCount": self.page_state().get("fileCount", 0),
        }

    def _relocate_plan_for_audit(self, plan):
        """Refresh all field markers in one read-only scan after a page re-render."""
        try:
            fields = self.page.evaluate(SCAN_FIELDS_JS)
        except PlaywrightError:
            return 0
        fields = self._normalize_scanned_sections(self._coalesce_date_fields(fields))
        counts = {}
        locator_counts = {}
        by_locator_key = {}
        by_signature = {}
        by_fallback = {}
        for field in fields:
            signature = self._field_signature(field, counts)
            locator_key = self._field_locator_key(field, locator_counts)
            field["locatorKey"] = locator_key
            by_locator_key[locator_key] = field
            by_signature[signature] = field
            fallback_key = (
                self._section_name(field),
                self._primary_label(field) or field.get("label") or "",
                field.get("type") or "",
                field.get("cardIndex"),
            )
            by_fallback[fallback_key] = field
        relocated = 0
        for item in plan or []:
            field = by_locator_key.get(item.get("locatorKey") or "")
            if not field:
                field = by_signature.get(item.get("signature") or "")
            if not field:
                fallback_key = (
                    item.get("section") or "",
                    item.get("displayLabel") or item.get("primaryLabel") or item.get("label") or "",
                    item.get("type") or "",
                    item.get("cardIndex"),
                )
                field = by_fallback.get(fallback_key)
            if not field:
                continue
            item["id"] = field.get("id")
            item["ids"] = field.get("ids")
            item["locatorKey"] = field.get("locatorKey", item.get("locatorKey"))
            item["cardIndex"] = field.get("cardIndex", item.get("cardIndex"))
            item["hotjobControl"] = field.get("hotjobControl", item.get("hotjobControl"))
            item["zhiyeControl"] = field.get("zhiyeControl", item.get("zhiyeControl"))
            item["mokahrTitle"] = field.get("mokahrTitle", item.get("mokahrTitle"))
            relocated += 1
        return relocated

    def _fill_js_items(self, items):
        if not items:
            return {"filled": 0, "failed": []}
        try:
            return self.page.evaluate(FILL_FIELDS_JS, items)
        except PlaywrightError as error:
            if not self._is_destroyed_execution_context(error):
                raise
            self.log("页面在批量填写时发生重渲染，改为逐项重定位后继续填写。")
            self._wait_for_page_stable_after_rerender()
            return self._fill_js_items_one_by_one(items)

    @staticmethod
    def _is_destroyed_execution_context(error):
        message = str(error or "").lower()
        return any(
            token in message
            for token in [
                "execution context was destroyed",
                "cannot find context with specified id",
                "most likely because of a navigation",
            ]
        )

    def _wait_for_page_stable_after_rerender(self):
        try:
            self.page.wait_for_function(
                """() => document.readyState === 'interactive' || document.readyState === 'complete'""",
                timeout=5000,
            )
        except PlaywrightError:
            pass
        try:
            self.page.evaluate(
                """() => new Promise(resolve => requestAnimationFrame(
  () => requestAnimationFrame(() => resolve(true))
))"""
            )
        except PlaywrightError:
            pass

    def _fill_js_items_one_by_one(self, items):
        filled = 0
        failed = []
        for item in items:
            attempts = 2 if self._is_feishu_page() else 1
            last_error = ""
            for attempt in range(attempts):
                try:
                    self._refresh_item_locator(item)
                    result = self.page.evaluate(FILL_FIELDS_JS, [item])
                    filled += int(result.get("filled", 0))
                    failed.extend(result.get("failed") or [])
                    break
                except PlaywrightError as error:
                    last_error = str(error)
                    if self._is_destroyed_execution_context(error) and attempt + 1 < attempts:
                        self.log(
                            f"字段“{item.get('displayLabel') or item.get('label') or item.get('id')}”填写时再次重渲染，重新定位后重试。"
                        )
                        self._wait_for_page_stable_after_rerender()
                        continue
                    failed.append({
                        "id": item.get("id"),
                        "label": item.get("displayLabel") or item.get("label"),
                        "reason": last_error or "页面重渲染后仍无法确认写入",
                    })
                    break
                except Exception as error:
                    failed.append({
                        "id": item.get("id"),
                        "label": item.get("displayLabel") or item.get("label"),
                        "reason": str(error),
                    })
                    break
        return {"filled": filled, "failed": failed}

    def _is_dji_page(self):
        try:
            host = urllib.parse.urlparse(self.page.url or "").hostname or ""
        except Exception:
            return False
        return host.endswith("careers.dji.com")

    def _is_mokahr_page(self):
        try:
            host = urllib.parse.urlparse(self.page.url or "").hostname or ""
        except Exception:
            return False
        return host.endswith("mokahr.com")

    def _is_feishu_page(self):
        try:
            return FeishuAdapter.matches_url(self.page.url or "")
        except Exception:
            return False

    def _is_zhiye_page(self):
        try:
            return ZhiyeAdapter.matches_url(self.page.url or "")
        except Exception:
            return False

    def _is_hotjob_page(self):
        try:
            return HotjobAdapter.matches_url(self.page.url or "")
        except Exception:
            return False

    def _fill_dji_plan(self, selected):
        self.log(f"准备使用 DJI 专用流程填写 {len(selected)} 个已确认字段。")
        dji_items = [item for item in selected if self._dji_needs_dedicated_fill(item)]
        native_items = [item for item in selected if item not in dji_items]
        result = self.page.evaluate(FILL_FIELDS_JS, native_items) if native_items else {"filled": 0, "failed": []}
        filled = int(result.get("filled", 0))
        failed = list(result.get("failed") or [])
        for item in dji_items:
            try:
                if self._fill_dji_item(item):
                    filled += 1
                else:
                    failed.append({
                        "id": item.get("id"),
                        "label": item.get("displayLabel") or item.get("label"),
                        "reason": "DJI 专用控件未能确认写入",
                    })
            except Exception as error:
                failed.append({
                    "id": item.get("id"),
                    "label": item.get("displayLabel") or item.get("label"),
                    "reason": str(error),
                })
        self.log(f"已填写 {filled} 项；失败/需人工 {len(failed)} 项。")
        for item in failed[:12]:
            self.log(f"- 未填写：{item.get('label', item.get('id', '未知字段'))}；原因：{item.get('reason', '未知')}")
        return {"filled": filled, "failed": failed}

    def _dji_needs_dedicated_fill(self, item):
        path = item.get("path") or ""
        label = item.get("displayLabel") or item.get("label") or ""
        raw = item.get("rawLabel") or ""
        if item.get("type") == "date_group":
            return True
        if "请选择" in raw:
            return True
        if label in {
            "性别", "最高学历", "出生日期", "招聘信息来源", "是否接受意向城市调剂",
            "当前所在国家", "请输入就读学校", "学历", "请输入专业名称", "成绩排名", "是否有实验室经历",
        }:
            return True
        if path.startswith("education.") and path.endswith((".college", ".gpa")):
            return False
        return path in {
            "basic.birth_date", "basic.gender", "basic.current_country", "preferences.source",
            "preferences.accept_city_adjustment",
        } or path.startswith("education.")

    def _fill_dji_item(self, item):
        path = item.get("path") or ""
        value = str(item.get("value") or "").strip()
        if not value:
            return False
        if item.get("type") == "date_group":
            return self._fill_dji_month_range(item, value)
        label = item.get("displayLabel") or item.get("label") or ""
        title = self._dji_title_for_item(item)
        if path == "basic.birth_date":
            return self.page.evaluate(DJI_FILL_TEXT_FIELD_JS, {"title": title, "value": value})
        if title:
            return self._fill_dji_select_locator(title, value, self._select_candidates(value, item))
        return False

    def _fill_dji_select_locator(self, title, value, candidates):
        page = self._require_page()
        field = self._dji_field_locator_by_exact_title(title)
        try:
            field.scroll_into_view_if_needed(timeout=4000)
            control = field.locator(".sd-Dropdown-container-282zZ, .sd-Input-container-3OoVt, input, textarea").first
            control.click(timeout=4000, force=True)
            time.sleep(0.5)
            options = page.locator(
                ".sd-Dropdown-dropdown-1c-rG .sd-Select-common-item-3mSTZ, "
                ".sd-Dropdown-dropdown-1c-rG .sd-Menu-container-3HY1z"
            )
            wanted = self._dji_locator_candidates(title, value, candidates)
            if options.count() == 0:
                try:
                    input_box = field.locator("input:not([type=hidden]), textarea").first
                    input_box.fill(value, timeout=1500)
                    time.sleep(0.8)
                except PlaywrightError:
                    pass
            for candidate in wanted:
                if self._click_dji_visible_option(options, candidate):
                    time.sleep(0.3)
                    return True
            return False
        except PlaywrightError:
            return False

    def _dji_field_locator_by_exact_title(self, title):
        page = self._require_page()
        fields = page.locator(".apply-field-Q2iJ7AtQGX")
        fallback_index = None
        count = min(fields.count(), 120)
        for index in range(count):
            field = fields.nth(index)
            try:
                title_text = field.locator(".title-IWWQ0Xa4L7").first.inner_text(timeout=500)
            except PlaywrightError:
                continue
            normalized = title_text.replace("*", "").strip()
            if normalized == title:
                return field
            if fallback_index is None and normalized.startswith(title):
                fallback_index = index
        if fallback_index is not None:
            return fields.nth(fallback_index)
        return fields.filter(has=page.locator(".title-IWWQ0Xa4L7", has_text=title)).first

    def _click_dji_visible_option(self, options, candidate):
        target = normalize(candidate)
        try:
            count = min(options.count(), 80)
        except PlaywrightError:
            return False
        for index in range(count):
            option = options.nth(index)
            try:
                text = normalize(option.inner_text(timeout=400))
            except PlaywrightError:
                continue
            if self._dji_option_text_matches(text, target):
                option.click(timeout=1500, force=True)
                return True
        return False

    def _dji_option_text_matches(self, text, target):
        if not text or not target:
            return False
        if text == target:
            return True
        numeric_target = re.fullmatch(r"0*(\d{1,4})(?:年|月)?", target)
        if numeric_target:
            target_number = int(numeric_target.group(1))
            numeric_text = re.fullmatch(r"0*(\d{1,4})(?:年|月)?", text)
            return bool(numeric_text and int(numeric_text.group(1)) == target_number)
        return target in text or text in target

    def _dji_locator_candidates(self, title, value, candidates):
        ordered = []
        def add(*items):
            for item in items:
                text = str(item or "").strip()
                if text and text not in ordered:
                    ordered.append(text)
        if title == "招聘信息来源":
            add("官网", value)
        elif title in {"学历", "最高学历"}:
            if value in {"研究生", "硕士", "硕士研究生"}:
                add("硕士", "研究生", "硕士研究生")
            elif value == "博士研究生":
                add("博士", value)
        add(*(candidates or []), value)
        return ordered

    def _dji_title_for_item(self, item):
        label = item.get("displayLabel") or item.get("label") or ""
        path = item.get("path") or ""
        mapping = {
            "请输入手机号": "手机号码",
            "性别": "性别",
            "最高学历": "最高学历",
            "出生日期": "出生日期",
            "招聘信息来源": "招聘信息来源",
            "是否接受意向城市调剂": "是否接受意向城市调剂",
            "当前所在国家": "当前所在国家",
            "请输入就读学校": "学校名称",
            "学历": "学历",
            "请输入专业名称": "专业名称",
            "成绩排名": "成绩排名",
            "是否有实验室经历": "是否有实验室经历",
        }
        if label in mapping:
            return mapping[label]
        path_mapping = {
            "basic.gender": "性别",
            "education.0.education_level": "最高学历",
            "basic.birth_date": "出生日期",
            "preferences.source": "招聘信息来源",
            "preferences.accept_city_adjustment": "是否接受意向城市调剂",
            "basic.current_country": "当前所在国家",
        }
        if path in path_mapping:
            return path_mapping[path]
        if path.startswith("education.") and path.endswith(".school"):
            return "学校名称"
        if path.startswith("education.") and path.endswith(".degree"):
            return "学历"
        if path.startswith("education.") and path.endswith(".major"):
            return "专业名称"
        if path.startswith("education.") and path.endswith(".rank"):
            return "成绩排名"
        if path.startswith("education.") and path.endswith(".lab"):
            return "是否有实验室经历"
        return label

    def _fill_dji_month_range(self, item, value):
        match = re.search(r"(\d{4})\D+(\d{1,2})", value)
        if not match:
            return False
        year = match.group(1)
        month = str(int(match.group(2)))
        ids = item.get("ids") or {}
        year_id = ids.get("year")
        month_id = ids.get("month")
        if year_id and month_id:
            return (
                self._fill_date_select_part(year_id, [year, f"{year}年"], expected=year)
                and self._fill_date_select_part(
                    month_id,
                    [f"{month}月", month.zfill(2), f"{month.zfill(2)}月", month],
                    expected=month,
                )
            )
        path = item.get("path") or ""
        collection = path.split(".", 1)[0] if "." in path else ""
        try:
            item_index = int(path.split(".")[1])
        except (IndexError, ValueError):
            item_index = 0
        attr = path.rsplit(".", 1)[-1]
        part = "start" if attr == "start_date" else "end"
        return self._fill_dji_month_range_locator(collection, item_index, part, year, month)

    def _fill_dji_month_range_locator(self, collection, item_index, part, year, month):
        page = self._require_page()
        section_name = {
            "education": "教育背景",
            "internships": "实习经历",
            "projects": "项目经验",
            "awards": "获奖经历",
        }.get(collection)
        if not section_name:
            return False
        try:
            block = page.locator(".apply-block-KRDTLLb5hU").filter(has_text=section_name).first
            group = block.locator(".month-range-select").nth(item_index)
            start_slot = 0 if part == "start" else 2
            month_slot = 1 if part == "start" else 3
            return (
                self._choose_dji_month_option(group, start_slot, [year, f"{year}年"])
                and self._choose_dji_month_option(group, month_slot, [month, f"{month}月", str(month).zfill(2)])
            )
        except PlaywrightError:
            return False

    def _choose_dji_month_option(self, group, slot, candidates):
        page = self._require_page()
        try:
            controls = group.locator(".sd-Dropdown-container-282zZ")
            control = controls.nth(slot)
            control.scroll_into_view_if_needed(timeout=4000)
            control.click(timeout=4000, force=True)
            time.sleep(0.4)
            options = page.locator(
                ".sd-Dropdown-dropdown-1c-rG .sd-Select-common-item-3mSTZ, "
                ".sd-Dropdown-dropdown-1c-rG .sd-Menu-container-3HY1z"
            )
            for candidate in candidates:
                if self._click_dji_visible_option(options, candidate):
                    time.sleep(0.25)
                    return True
            return False
        except PlaywrightError:
            return False

    def _needs_mouse_fill(self, item):
        path = item.get("path") or ""
        label = item.get("displayLabel") or item.get("label") or ""
        raw_label = item.get("rawLabel") or item.get("label") or ""
        if self._is_hotjob_page() and item.get("hotjobControl"):
            return True
        if self._is_zhiye_page() and (item.get("zhiyeControl") or item.get("manual")):
            return True
        if item.get("manual"):
            return True
        if (
            self._is_mokahr_page()
            and path.startswith("education.")
            and path.endswith((".school", ".major"))
        ):
            return True
        # Some sites render school and major as ordinary editable inputs.
        # Sending a real free-text input through an autocomplete handler is as
        # incorrect as injecting text into a query-backed widget.
        if (
            path.startswith("education.")
            and path.endswith((".school", ".major"))
            and item.get("type") in {"input", "text", "textarea"}
            and not item.get("manual")
            and "请选择" not in raw_label
        ):
            return False
        if path == "basic.native_place":
            return True
        if path in {
            "basic.birth_date",
            "basic.gender",
            "basic.current_country",
            "preferences.source",
            "preferences.accept_city_adjustment",
        }:
            return True
        if path.startswith("education.") and path.endswith((
            ".school",
            ".major",
            ".degree",
            ".education_level",
            ".education_type",
            ".training_type",
            ".rank",
            ".lab",
        )):
            return True
        if (path.startswith("education.") or path.startswith("internships.")) and (
            path.endswith(".start_date") or path.endswith(".end_date")
        ):
            return True
        if "请选择" in raw_label:
            return True
        return label == "至今"

    def _fill_mouse_items(self, items):
        filled = 0
        failed = []
        for index, item in enumerate(items):
            try:
                # Scanning and every committed custom value may replace all
                # data-caa-id markers. Re-locate every custom item immediately
                # before operating it, including the first broad pass.
                if not self._refresh_item_locator(item):
                    failed.append({
                        "id": item.get("id"),
                        "label": item.get("displayLabel") or item.get("label"),
                        "reason": "自定义控件在操作前无法按 section/card/label 重新定位",
                    })
                    continue
                if self._fill_mouse_item(item):
                    filled += 1
                else:
                    failed.append({"id": item.get("id"), "label": item.get("displayLabel") or item.get("label"), "reason": "自定义控件未能确认写入"})
            except Exception as error:
                failed.append({"id": item.get("id"), "label": item.get("displayLabel") or item.get("label"), "reason": str(error)})
            if self._is_hotjob_page() and failed:
                for pending in items[index + 1:]:
                    failed.append({
                        "id": pending.get("id"),
                        "label": pending.get("displayLabel") or pending.get("label"),
                        "reason": "前一 Hotjob 自定义控件失败，本轮广填已停止，未尝试",
                    })
                break
        return {"filled": filled, "failed": failed}

    def _refresh_item_locator(self, item):
        try:
            fields = self.page.evaluate(SCAN_FIELDS_JS)
        except PlaywrightError:
            return False
        fields = self._normalize_scanned_sections(self._coalesce_date_fields(fields))
        counts = {}
        locator_counts = {}
        wanted_signature = item.get("signature") or ""
        wanted_locator_key = item.get("locatorKey") or ""
        wanted_label = item.get("displayLabel") or item.get("primaryLabel") or item.get("label") or ""
        wanted_section = item.get("section") or ""
        wanted_type = item.get("type") or ""
        fallback = None
        for field in fields:
            signature = self._field_signature(field, counts)
            locator_key = self._field_locator_key(field, locator_counts)
            display_label = self._primary_label(field) or field.get("label") or ""
            section = self._section_name(field)
            if wanted_locator_key and locator_key == wanted_locator_key:
                fallback = (field, signature, locator_key)
                break
            if signature == wanted_signature:
                fallback = (field, signature, locator_key)
                break
            if not fallback and display_label == wanted_label and (not wanted_section or section == wanted_section) and (not wanted_type or field.get("type") == wanted_type):
                fallback = (field, signature, locator_key)
        if not fallback:
            return False
        field, signature, locator_key = fallback
        item["id"] = field.get("id")
        item["ids"] = field.get("ids")
        item["label"] = field.get("label") or field.get("context") or item.get("label")
        item["rawLabel"] = field.get("label") or field.get("context") or item.get("rawLabel") or ""
        item["displayLabel"] = self._primary_label(field) or item.get("displayLabel")
        item["primaryLabel"] = self._primary_label(field) or item.get("primaryLabel")
        item["section"] = self._section_name(field) or item.get("section")
        item["signature"] = signature
        item["locatorKey"] = locator_key
        item["cardIndex"] = field.get("cardIndex", item.get("cardIndex"))
        item["hotjobControl"] = field.get("hotjobControl", item.get("hotjobControl"))
        item["zhiyeControl"] = field.get("zhiyeControl", item.get("zhiyeControl"))
        item["mokahrTitle"] = field.get("mokahrTitle", item.get("mokahrTitle"))
        return True

    def _fill_mouse_item(self, item):
        path = item.get("path") or ""
        label = item.get("displayLabel") or item.get("label") or ""
        value = str(item.get("value") or "").strip()
        if self._is_hotjob_page():
            result = self._fill_hotjob_item(item, value)
            if result is not None:
                return result
        if self._is_zhiye_page():
            result = self._fill_zhiye_item(item, value)
            if result is not None:
                return result
        if self._is_mokahr_page():
            result = self._fill_mokahr_item(item, value)
            if result is not None:
                return result
        if path == "basic.native_place":
            return self._fill_area_selector(item, value)
        if path == "basic.birth_date":
            return self._fill_text_like_control(item, value)
        if path in {
            "basic.gender",
            "basic.current_country",
            "preferences.source",
            "preferences.accept_city_adjustment",
        }:
            return self._fill_select_list(item, value)
        if path.startswith("education.") and path.endswith((
            ".school",
            ".major",
            ".degree",
            ".education_level",
            ".education_type",
            ".training_type",
            ".rank",
            ".lab",
        )):
            return self._fill_select_list(item, value)
        if "请选择" in (item.get("rawLabel") or ""):
            return self._fill_select_list(item, value)
        if label == "至今" or value == "是" and path.startswith("internships.") and path.endswith(".end_date"):
            return self._fill_checkbox(item, True)
        if (path.startswith("education.") or path.startswith("internships.")) and (
            path.endswith(".start_date") or path.endswith(".end_date")
        ):
            if self._is_feishu_page() and label == "起止时间" and item.get("type") == "input":
                return self._fill_feishu_month_input(item, value)
            if value == "至今":
                return True
            return self._fill_month_picker(item, value)
        return False

    def _fill_hotjob_item(self, item, value):
        """Fill one Hotjob Ant Design widget and verify its retained visible state."""
        if not value:
            return False
        control = item.get("hotjobControl") or ""
        if control == "select":
            return self._fill_hotjob_select(item, value)
        if control == "date":
            return self._fill_hotjob_date(item, value)
        if control in {"radio", "checkbox"}:
            return self._fill_hotjob_choice(item, value)
        return None

    def _hotjob_marked_locator(self, item):
        control_id = item.get("id") or ""
        if not control_id:
            return None
        locator = self.page.locator(f'[data-caa-id="{control_id}"]').first
        try:
            return locator if locator.count() else None
        except PlaywrightError:
            return None

    def _fill_hotjob_select(self, item, value):
        locator = self._hotjob_marked_locator(item)
        if locator is None:
            return False
        candidates = self._select_candidates(value, item)
        try:
            locator.scroll_into_view_if_needed(timeout=4000)
            wrapper = locator.locator(
                "xpath=ancestor-or-self::*[contains(concat(' ', normalize-space(@class), ' '), ' ant-select ') "
                "or contains(concat(' ', normalize-space(@class), ' '), ' ant-cascader-picker ')][1]"
            )
            target = wrapper if wrapper.count() else locator
            target.click(timeout=4000, force=True)
            search = target.locator("input:not([type=hidden])").first
            if search.count() and any(
                item.get("path", "").endswith(suffix)
                for suffix in (".school", ".major", ".company")
            ):
                try:
                    search.fill(value, timeout=2000)
                except PlaywrightError:
                    pass
            options = self.page.locator(
                ".ant-select-dropdown:not(.ant-select-dropdown-hidden) "
                ".ant-select-dropdown-menu-item:not(.ant-select-dropdown-menu-item-disabled), "
                ".ant-select-dropdown:not(.ant-select-dropdown-hidden) "
                ".ant-select-item-option:not(.ant-select-item-option-disabled), "
                "[role=option]"
            )
            options.first.wait_for(state="visible", timeout=4000)
            count = min(options.count(), 100)
            for candidate in candidates:
                wanted = normalize(candidate)
                for index in range(count):
                    option = options.nth(index)
                    try:
                        if not option.is_visible():
                            continue
                        text = normalize(option.inner_text(timeout=500))
                    except PlaywrightError:
                        continue
                    if text == wanted or text in wanted or wanted in text:
                        option.click(timeout=2000)
                        return self._wait_for_hotjob_visible_value(item, candidates)
            return False
        except PlaywrightError:
            return False

    def _hotjob_date_text(self, item, value):
        return full_date_with_first_day(value)

    def _fill_hotjob_date(self, item, value):
        if value in {"至今", "现在"}:
            return False
        date_text = self._hotjob_date_text(item, value)
        if not date_text:
            return False
        locator = self._hotjob_marked_locator(item)
        if locator is None:
            return False
        try:
            input_box = locator if locator.evaluate("el => el.tagName === 'INPUT'") else locator.locator("input").first
            if not input_box.count():
                return False
            input_box.scroll_into_view_if_needed(timeout=4000)
            try:
                input_box.fill(date_text, timeout=2500)
            except PlaywrightError:
                self.page.evaluate(
                    """({id, value}) => {
  const root = document.querySelector(`[data-caa-id="${CSS.escape(id)}"]`);
  const el = root?.tagName === 'INPUT' ? root : root?.querySelector('input');
  if (!el) return false;
  const descriptor = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  if (descriptor?.set) descriptor.set.call(el, value);
  else el.value = value;
  el.dispatchEvent(new InputEvent('input', {bubbles: true, data: value}));
  el.dispatchEvent(new Event('change', {bubbles: true}));
  return true;
}""",
                    {"id": item.get("id"), "value": date_text},
                )
            input_box.press("Enter", timeout=1500)
            input_box.press("Tab", timeout=1500)
            return self._wait_for_hotjob_visible_value(item, [date_text])
        except PlaywrightError:
            return False

    def _fill_hotjob_choice(self, item, value):
        locator = self._hotjob_marked_locator(item)
        if locator is None:
            return False
        wanted = normalize(value)
        yes_words = {"是", "接受", "有", "yes", "true"}
        no_words = {"否", "不接受", "无", "no", "false"}
        expected = yes_words if wanted in yes_words else (no_words if wanted in no_words else {wanted})
        try:
            form_item = locator.locator(
                "xpath=ancestor::*[contains(concat(' ', normalize-space(@class), ' '), ' ant-form-item ')][1]"
            )
            root = form_item if form_item.count() else locator.locator("xpath=..")
            options = root.locator(
                "label.ant-radio-wrapper,label.ant-checkbox-wrapper,"
                ".ant-radio-wrapper,.ant-checkbox-wrapper"
            )
            count = min(options.count(), 20)
            for index in range(count):
                option = options.nth(index)
                try:
                    text = normalize(option.inner_text(timeout=500))
                except PlaywrightError:
                    continue
                if any(word == text or word in text for word in expected):
                    option.click(timeout=2000)
                    return self._wait_for_hotjob_visible_value(item, expected)
            return False
        except PlaywrightError:
            return False

    def _wait_for_hotjob_visible_value(self, item, candidates, timeout=4000):
        values = [str(candidate or "") for candidate in candidates if str(candidate or "").strip()]
        try:
            self.page.wait_for_function(
                """({id, values}) => {
  const clean = text => String(text || '')
    .replace(/\\s+/g, ' ')
    .replace(/[：:，,./\\-年月日]/g, '')
    .trim()
    .toLowerCase();
  const root = document.querySelector(`[data-caa-id="${CSS.escape(id)}"]`);
  if (!root) return false;
  const type = (root.getAttribute('type') || '').toLowerCase();
  let actual = '';
  if (type === 'radio' || type === 'checkbox') {
    const group = root.name
      ? Array.from(document.querySelectorAll(`input[name="${CSS.escape(root.name)}"]`))
      : [root];
    const checked = group.find(input => input.checked);
    actual = checked?.closest('label,.ant-radio-wrapper,.ant-checkbox-wrapper')?.innerText
      || checked?.value
      || '';
  } else {
    const input = root.tagName === 'INPUT' ? root : root.querySelector('input,textarea,select');
    actual = input?.value
      || root.querySelector('.ant-select-selection-selected-value,.ant-select-selection-item')?.innerText
      || root.innerText
      || '';
  }
  const got = clean(actual);
  return values.some(value => {
    const wanted = clean(value);
    return wanted && (got === wanted || got.includes(wanted) || wanted.includes(got));
  });
}""",
                arg={"id": item.get("id"), "values": values},
                timeout=timeout,
            )
            return True
        except PlaywrightError:
            return False

    def _fill_zhiye_item(self, item, value):
        """Fill Phoenix/zhiye controls through their visible card and verify them."""
        if not value:
            return False
        if item.get("zhiyeControl") == "choice":
            return self._fill_zhiye_choice(item, value)
        path = item.get("path") or ""
        label = item.get("displayLabel") or item.get("label") or ""
        if path == "basic.native_place":
            result = self._fill_area_selector(item, value)
        elif path == "basic.birth_date":
            result = self._fill_text_like_control(item, value)
        elif item.get("type") == "date_group" and (
            path.startswith("education.") or path.startswith("internships.") or path.startswith("projects.")
        ):
            result = self._fill_month_picker(item, value)
        elif label == "至今" or (value == "是" and path.startswith("internships.") and path.endswith(".end_date")):
            result = self._fill_checkbox(item, True)
        elif path.endswith((".start_date", ".end_date")) and value != "至今":
            result = self._fill_month_picker(item, value)
        else:
            result = self._fill_select_list(item, value)
        if not result:
            return False
        return self._zhiye_visible_value_matches(item, value)

    def _fill_zhiye_choice(self, item, value):
        marker = f"caa-zhiye-choice-{int(time.time() * 1000)}"
        try:
            marked = self.page.evaluate(
                """
({value, marker, cardIndex}) => {
  const clean = text => String(text || '').replace(/\\s+/g, ' ').trim();
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const cards = Array.from(document.querySelectorAll('.form-part')).filter(visible);
  const card = cards[Number.isInteger(cardIndex) ? cardIndex : 0];
  if (!card) return false;
  const exact = Array.from(card.querySelectorAll('*'))
    .filter(visible)
    .filter(el => clean(el.innerText || el.textContent || '') === clean(value))
    .filter(el => !Array.from(el.children || []).some(child => clean(child.innerText || child.textContent || '') === clean(value)))
    .sort((a, b) => (a.getBoundingClientRect().width * a.getBoundingClientRect().height)
      - (b.getBoundingClientRect().width * b.getBoundingClientRect().height));
  const hit = exact[0];
  if (!hit) return false;
  const target = hit.closest('label,[role=radio],[role=option],.phoenix-radio,.phoenix-radioWrapper,.phoenix-checkbox') || hit;
  target.setAttribute('data-caa-zhiye-choice', marker);
  target.scrollIntoView({block: 'center', inline: 'nearest'});
  return true;
}
""",
                {"value": value, "marker": marker, "cardIndex": item.get("cardIndex", 0)},
            )
            if not marked:
                return False
            locator = self.page.locator(f'[data-caa-zhiye-choice="{marker}"]').first
            locator.click(timeout=3000, force=True)
            time.sleep(0.25)
            state = self.page.evaluate(
                """
marker => {
  const hit = document.querySelector(`[data-caa-zhiye-choice="${CSS.escape(marker)}"]`);
  if (!hit) return {present: false, selected: false};
  const nodes = [hit, hit.parentElement, hit.parentElement?.parentElement].filter(Boolean);
  const selected = nodes.some(node => {
    const input = node.querySelector?.('input[type=radio]');
    const text = `${node.getAttribute?.('aria-checked') || ''} ${node.getAttribute?.('data-checked') || ''} ${node.className || ''}`.toLowerCase();
    return !!input?.checked || /true|checked|selected|active|current/.test(text);
  });
  return {present: true, selected};
}
""",
                marker,
            )
            return bool(state.get("present") and state.get("selected"))
        except PlaywrightError:
            return False
        finally:
            try:
                self.page.evaluate(
                    "marker => document.querySelector(`[data-caa-zhiye-choice=\"${CSS.escape(marker)}\"]`)?.removeAttribute('data-caa-zhiye-choice')",
                    marker,
                )
            except PlaywrightError:
                pass

    def _zhiye_visible_value_matches(self, item, value):
        try:
            visible_text = self.page.evaluate(
                """
id => {
  const clean = text => String(text || '').replace(/\\s+/g, ' ').trim();
  const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  const card = el?.closest('.form-part');
  const field = el?.closest('.form-item, .form-item-container, [class*="formItem"], [class*="form-item"]') || el;
  const values = [el?.value, field?.innerText, field?.textContent, card?.innerText].filter(Boolean);
  return clean(values.join(' '));
}
""",
                item.get("id"),
            )
        except PlaywrightError:
            return False
        if self._select_value_visible(visible_text, value, value):
            return True
        if item.get("path") == "basic.native_place":
            parts = [part for part in re.split(r"[省市区县、 ]+", value) if part]
            return bool(parts) and all(part in visible_text for part in parts[-2:])
        return any(candidate and normalize(candidate) in normalize(visible_text) for candidate in self._select_candidates(value, item))

    def _fill_mokahr_item(self, item, value):
        path = item.get("path") or ""
        label = item.get("displayLabel") or item.get("label") or ""
        if not value:
            return False
        if item.get("type") == "date_group" and (
            path.startswith("education.") or path.startswith("internships.")
        ):
            return self._fill_mokahr_month_picker(item, value)
        title_map = {
            "请输入国家/地区": "国家/地区",
            "性别": "性别",
            "学历": "学历",
            "请输入就读学校": "学校名称",
            "学校名称": "学校名称",
            "请输入专业名称": "专业名称",
            "专业名称": "专业名称",
            "成绩排名": "成绩排名",
            "是否接收工作地点调剂": "是否接收工作地点调剂",
            "招聘信息获取渠道": "招聘信息获取渠道",
        }
        if label not in title_map:
            return None
        title = title_map[label]
        try:
            is_custom = bool(self.page.evaluate(
                """
id => {
  const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  const owner = el?.closest('.apply-field-Q2iJ7AtQGX, .item-CNFmjn2r6y, .item-half-mz_My7kExy, .form-item, .ant-form-item');
  return !!owner?.querySelector('.sd-Dropdown-container-282zZ, .sd-Input-addon-29hJw, [class*="Dropdown"]');
}
""",
                item.get("id"),
            ))
        except PlaywrightError:
            is_custom = True
        if not is_custom and item.get("type") in {"input", "text", "textarea", "email", "tel", "search"}:
            result = self._fill_js_items_one_by_one([item])
            return int(result.get("filled", 0) or 0) == 1 and not result.get("failed")
        candidates = self._select_candidates(value, item)
        if label == "成绩排名" and value == "前10%":
            candidates = ["专业前10%", "前10%"] + candidates
        return self._fill_mokahr_select_by_title(title, value, candidates, item=item)

    def _mokahr_field_locator_by_title(self, title):
        fields = self._mokahr_field_locators_by_title(title)
        return fields[0] if fields else None

    def _mokahr_field_locators_by_title(self, title):
        page = self._require_page()
        fields = page.locator(
            ".apply-field-Q2iJ7AtQGX, .item-CNFmjn2r6y, .item-half-mz_My7kExy"
        )
        if not fields.count():
            fields = page.locator(".form-item, .ant-form-item")
        count = min(fields.count(), 160)
        exact_indexes = []
        fallback_indexes = []
        for index in range(count):
            field = fields.nth(index)
            try:
                primary_title = field.locator(".title-IWWQ0Xa4L7, [class*='title-']").first
                if primary_title.count():
                    title_text = primary_title.inner_text(timeout=400)
                else:
                    title_text = field.locator(
                        "label, [class*='label']"
                    ).first.inner_text(timeout=400)
            except PlaywrightError:
                try:
                    title_text = field.inner_text(timeout=400)
                except PlaywrightError:
                    continue
            normalized = title_text.replace("*", "").strip()
            if normalized == title:
                exact_indexes.append(index)
            elif title in normalized:
                fallback_indexes.append(index)
        return [fields.nth(index) for index in (exact_indexes or fallback_indexes)]

    def _fill_mokahr_select_by_title(self, title, value, candidates, item=None):
        fields = self._mokahr_field_locators_by_title(title)
        if not fields:
            return False
        card_index = (item or {}).get("cardIndex")
        field_index = card_index if isinstance(card_index, int) and card_index >= 0 else 0
        if field_index >= len(fields):
            return False
        field = fields[field_index]
        if field is None:
            return False
        return self._fill_mokahr_select_field(field, title, value, candidates)

    def _fill_mokahr_all_selects_by_title(self, title, value, candidates):
        filled_any = False
        for index in range(12):
            fields = self._mokahr_field_locators_by_title(title)
            if index >= len(fields):
                break
            field = fields[index]
            visible = self._mokahr_field_text(field)
            if self._mokahr_value_matches(visible, value, value):
                filled_any = True
                continue
            if self._fill_mokahr_select_field(field, title, value, candidates):
                filled_any = True
                time.sleep(0.25)
        return filled_any

    def _fill_mokahr_select_field(self, field, title, value, candidates):
        try:
            field.scroll_into_view_if_needed(timeout=4000)
            for attempt in range(1 if self.one_pass else 2):
                if not self._open_mokahr_select(field):
                    return False
                if title in {"学校名称", "专业名称"}:
                    try:
                        input_box = field.locator("input:not([type=hidden])").first
                        input_box.fill(value, timeout=2000)
                        time.sleep(0.9)
                    except PlaywrightError:
                        pass
                for candidate in candidates:
                    if self._click_mokahr_visible_option(candidate, value):
                        time.sleep(0.45)
                        try:
                            self.page.keyboard.press("Escape")
                        except PlaywrightError:
                            pass
                        visible = self._mokahr_field_text(field)
                        if self._mokahr_value_matches(visible, candidate, value):
                            return True
                        if not self.one_pass and attempt == 0:
                            break
                try:
                    self.page.keyboard.press("Escape")
                except PlaywrightError:
                    pass
            return False
        except PlaywrightError:
            return False

    def _open_mokahr_select(self, field):
        try:
            addon = field.locator(".sd-Input-addon-29hJw").first
            if addon.count():
                addon.click(timeout=3000, force=True)
            else:
                field.locator(".sd-Dropdown-container-282zZ, .sd-Input-container-3OoVt, input").first.click(timeout=3000, force=True)
            time.sleep(0.35)
            return True
        except PlaywrightError:
            return False

    def _mokahr_field_text(self, field):
        try:
            return field.evaluate(
                """
el => {
  const clean = value => String(value || '').replace(/\\s+/g, ' ').trim();
  const visible = node => {
    const rect = node.getBoundingClientRect();
    const style = getComputedStyle(node);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const displayValues = Array.from(el.querySelectorAll('.sd-Input-display-value-1RTHN, [class*="display-value"]'))
    .filter(visible)
    .map(node => node.innerText || node.textContent || '');
  const values = Array.from(el.querySelectorAll('input:not([type=hidden]), textarea'))
    .filter(visible)
    .map(node => node.value);
  return clean([...displayValues, ...values].filter(Boolean).join(' '));
}
"""
            )
        except PlaywrightError:
            return ""

    def _click_mokahr_visible_option(self, candidate, value):
        point = self.page.evaluate(
            """
({candidate, value}) => {
  const clean = text => String(text || '')
    .replace(/\\s+/g, ' ')
    .replace(/（/g, '(')
    .replace(/）/g, ')')
    .replace(/[：:]/g, '')
    .trim()
    .toLowerCase();
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const target = clean(candidate);
  const fallback = clean(value);
  const nodes = Array.from(document.querySelectorAll(
    '.sd-Dropdown-dropdown-1c-rG .sd-Select-common-item-3mSTZ, ' +
    '.sd-Dropdown-dropdown-1c-rG .sd-Menu-container-3HY1z, ' +
    '.sd-Dropdown-dropdown-1c-rG .option-label-p2B4XVc4Pn, ' +
    '.sd-Dropdown-dropdown-1c-rG [role=option], ' +
    '.sd-Dropdown-dropdown-1c-rG li, ' +
    '.common-unmodeled-layer .sd-Select-common-item-3mSTZ, ' +
    '.common-unmodeled-layer [role=option], ' +
    '.common-unmodeled-layer li, ' +
    '[class*="Dropdown"] [role=option], ' +
    '[class*="dropdown"] [role=option]'
  )).filter(visible);
  const textOf = el => clean(el.innerText || el.textContent || '');
  const exact = nodes.find(el => textOf(el) === target);
  const token = nodes.find(el => {
    const text = textOf(el);
    return text && target && text.split(/\\s+/).includes(target);
  });
  const contains = nodes.find(el => {
    const text = textOf(el);
    if (!text) return false;
    if (target && target.length > 1 && text.includes(target)) return true;
    return !!(fallback && fallback.length > 1 && text.includes(fallback));
  });
  const hit = exact || token || contains;
  if (!hit) return null;
  const option = hit.closest('.sd-Select-common-item-3mSTZ, .sd-Menu-container-3HY1z') || hit;
  option.scrollIntoView({block: 'center', inline: 'nearest'});
  const rect = option.getBoundingClientRect();
  return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2, text: textOf(option)};
}
""",
            {"candidate": candidate, "value": value},
        )
        if point:
            if not self._safe_mouse_click(point["x"], point["y"]):
                return False
            time.sleep(0.35)
            return True
        return False

    def _mokahr_value_matches(self, visible_text, candidate, value):
        def mokahr_normalize(text):
            return normalize(text).replace("（", "(").replace("）", ")")
        visible = mokahr_normalize(visible_text)
        wanted = mokahr_normalize(value)
        option = mokahr_normalize(candidate)
        if len(wanted) == 1:
            return visible == wanted or visible.split() == [wanted]
        if len(option) == 1:
            return visible == option or visible.split() == [option]
        if wanted and wanted in visible:
            return True
        if option and option in visible:
            return True
        if wanted == "前10%" and "专业前10%" in visible:
            return True
        return False

    def _fill_mokahr_month_picker(self, item, value):
        date_text = full_date_with_first_day(value)
        if not date_text:
            return False
        target_year, month_text, day_text = date_text.split("-")
        target_month = str(int(month_text))
        target_day = str(int(day_text))
        ids = item.get("ids") or {}
        year_id = ids.get("year")
        month_id = ids.get("month")
        if not year_id or not month_id:
            return False
        filled = (
            self._fill_mokahr_date_part(year_id, [target_year, f"{target_year}年"], target_year)
            and self._fill_mokahr_date_part(
                month_id,
                [f"{target_month}月", f"{int(target_month):02d}月", target_month, f"{int(target_month):02d}"],
                target_month,
            )
        )
        day_id = ids.get("day")
        if not filled or not day_id:
            return filled
        return self._fill_mokahr_date_part(
            day_id,
            [f"{target_day}日", f"{int(target_day):02d}日", target_day, f"{int(target_day):02d}"],
            target_day,
        )

    def _fill_mokahr_date_part(self, control_id, candidates, expected):
        if not self._click_mokahr_control_addon_by_id(control_id):
            return False
        for candidate in candidates:
            if self._click_mokahr_visible_option(candidate, expected):
                time.sleep(0.25)
                return self._date_select_part_matches(control_id, expected)
        self.page.keyboard.press("Escape")
        return False

    def _click_mokahr_control_addon_by_id(self, control_id):
        point = self.page.evaluate(
            """
id => {
  const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  if (!el) return null;
  const item = el.closest('.apply-field-Q2iJ7AtQGX, .item-CNFmjn2r6y, .item-half-mz_My7kExy') || el;
  item.scrollIntoView({block: 'center', inline: 'center'});
  const target = item.querySelector('.sd-Input-addon-29hJw')
    || el.closest('.sd-Dropdown-container-282zZ')
    || el;
  const rect = target.getBoundingClientRect();
  return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
}
""",
            control_id,
        )
        if not point:
            return False
        if not self._safe_mouse_click(point["x"], point["y"]):
            return False
        time.sleep(0.35)
        return True

    def _click_item_control(self, item, target_selector=".phoenix-select, .ud__select, .atsx-select, [class*='select'], [class*='picker'], input, textarea, select, .phoenix-checkbox"):
        self._dismiss_cookies()
        point = self.page.evaluate(
            """
({id, targetSelector}) => {
  const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  if (!el) return null;
  const item = el.closest('.apply-field-Q2iJ7AtQGX, .form-item, .ant-form-item, .el-form-item, .ud-formily-item, .atsx-form-item') || el.closest('label') || el;
  item.scrollIntoView({block: 'center', inline: 'center'});
  const target = el.closest('.sd-Dropdown-container-282zZ, .sd-Input-container-3OoVt, .phoenix-select, .ud__select, .atsx-select, [class*="select"], [class*="picker"]')
    || item.querySelector('.sd-Dropdown-container-282zZ, .sd-Input-container-3OoVt')
    || item.querySelector(targetSelector)
    || el;
  const rect = target.getBoundingClientRect();
  return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
}
""",
            {"id": item.get("id"), "targetSelector": target_selector},
        )
        if not point:
            return False
        if not self._safe_mouse_click(point["x"], point["y"]):
            return False
        time.sleep(0.35)
        return True

    def _fill_text_like_control(self, item, value):
        if not self._click_item_control(item, target_selector="input, textarea, [class*='picker']"):
            return False
        try:
            self.page.keyboard.press("Meta+A")
            self.page.keyboard.type(value, delay=10)
            self.page.keyboard.press("Enter")
            time.sleep(0.35)
            text = self._field_visible_text(item)
            return value in text or value.replace("-", "/") in text or value.replace("-", ".") in text
        except PlaywrightError:
            return False

    def _fill_feishu_month_input(self, item, value):
        match = re.search(r"(\d{4})\D+(\d{1,2})", str(value or ""))
        if not match:
            return False
        formatted = f"{match.group(1)}-{int(match.group(2)):02d}"
        try:
            result = self.page.evaluate(
                """
({id, value}) => {
  const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  if (!el) return false;
  const proto = HTMLInputElement.prototype;
  const descriptor = Object.getOwnPropertyDescriptor(proto, 'value');
  el.focus();
  if (descriptor && descriptor.set) descriptor.set.call(el, value);
  else el.value = value;
  try {
    el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: value }));
  } catch (error) {
    el.dispatchEvent(new Event('input', { bubbles: true }));
  }
  el.dispatchEvent(new Event('change', { bubbles: true }));
  el.dispatchEvent(new Event('blur', { bubbles: true }));
  return (el.value || '').trim() === value;
}
""",
                {"id": item.get("id"), "value": formatted},
            )
        except PlaywrightError:
            return False
        if not result:
            return False
        time.sleep(0.15)
        return self.page.evaluate(
            """
({id, value}) => {
  const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  return !!el && (el.value || '').trim() === value;
}
""",
            {"id": item.get("id"), "value": formatted},
        )

    def _click_control_by_id(self, control_id, target_selector=".phoenix-select, .ud__select, .atsx-select, [class*='select'], [class*='picker'], input, textarea, select"):
        self._dismiss_cookies()
        point = self.page.evaluate(
            """
({id, targetSelector}) => {
  const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  if (!el) return null;
  const item = el.closest('.apply-field-Q2iJ7AtQGX, .form-item, .ant-form-item, .el-form-item, .ud-formily-item, .atsx-form-item') || el.closest('label') || el;
  item.scrollIntoView({block: 'center', inline: 'center'});
  const target = el.closest('.sd-Dropdown-container-282zZ, .sd-Input-container-3OoVt, .phoenix-select, .ud__select, .atsx-select, [class*="select"], [class*="picker"]')
    || item.querySelector('.sd-Dropdown-container-282zZ, .sd-Input-container-3OoVt')
    || item.querySelector(targetSelector)
    || el;
  const rect = target.getBoundingClientRect();
  return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
}
""",
            {"id": control_id, "targetSelector": target_selector},
        )
        if not point:
            return False
        if not self._safe_mouse_click(point["x"], point["y"]):
            return False
        time.sleep(0.35)
        return True

    def _visible_point_for_text(self, text, selector="*"):
        return self.page.evaluate(
            """
({text, selector}) => {
  const clean = value => String(value || '').replace(/\\s+/g, ' ').trim();
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const nodes = Array.from(document.querySelectorAll(selector)).filter(visible);
  const exact = nodes.find(el => clean(el.innerText || el.textContent || '') === text);
  const hit = exact || nodes.find(el => clean(el.innerText || el.textContent || '').includes(text));
  if (!hit) return null;
  const rect = hit.getBoundingClientRect();
  return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2, text: clean(hit.innerText || hit.textContent || '')};
}
""",
            {"text": text, "selector": selector},
        )

    def _click_visible_text(self, text, selector="*", delay=0.25):
        point = self._visible_point_for_text(text, selector)
        if not point:
            return False
        if not self._safe_mouse_click(point["x"], point["y"]):
            return False
        time.sleep(delay)
        return True

    def _field_visible_text(self, item):
        return self.page.evaluate(
            """
id => {
  const clean = value => String(value || '').replace(/\\s+/g, ' ').trim();
  const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  const item = el?.closest('.apply-field-Q2iJ7AtQGX, .item-CNFmjn2r6y, .item-half-mz_My7kExy, .form-item, .ant-form-item, .el-form-item, .ud-formily-item, .atsx-form-item') || el;
  return clean(item?.innerText || item?.textContent || '');
}
""",
            item.get("id"),
        )

    def _fill_select_list(self, item, value):
        candidates = self._select_candidates(value, item)
        native_select = self._native_select_locator(item)
        if native_select is not None:
            for candidate in candidates:
                try:
                    native_select.select_option(label=candidate, timeout=1500)
                    self.page.keyboard.press("Tab")
                    time.sleep(0.15)
                    self._refresh_item_locator(item)
                    if self._retained_custom_value_matches(item, [candidate, *candidates]):
                        return True
                except PlaywrightError:
                    continue
            return False
        if self._retained_custom_value_matches(item, candidates):
            return True

        # Try two different commit mechanisms at most.  Directly injecting a
        # query into the backing input is never a successful autocomplete
        # commit: a visible option must be selected and survive blur/re-render.
        for strategy in ("locator", "keyboard"):
            if strategy == "keyboard" and not self._refresh_item_locator(item):
                break
            if not self._click_item_control(item):
                continue
            self._type_query_into_select(item, value)
            time.sleep(0.45)
            match = self._matching_visible_option(candidates)
            if not match:
                try:
                    self.page.keyboard.press("Escape")
                except PlaywrightError:
                    pass
                continue
            option, candidate, visible_index = match
            try:
                if strategy == "locator":
                    option.click(timeout=2500, force=True)
                else:
                    self._focus_select_query(item)
                    for _ in range(visible_index + 1):
                        self.page.keyboard.press("ArrowDown")
                    self.page.keyboard.press("Enter")
                time.sleep(0.3)
                self.page.keyboard.press("Tab")
            except PlaywrightError:
                continue
            time.sleep(0.35)
            self._refresh_item_locator(item)
            if self._retained_custom_value_matches(item, [candidate, *candidates]):
                return True
            try:
                self.page.keyboard.press("Escape")
            except PlaywrightError:
                pass
        return False

    def _native_select_locator(self, item):
        control_id = item.get("id") or ""
        if not control_id:
            return None
        try:
            locator = self.page.locator(f'select[data-caa-id="{control_id}"]').first
            return locator if locator.count() else None
        except PlaywrightError:
            return None

    @staticmethod
    def _option_text(text):
        return re.sub(r"\s+", "", str(text or "")) \
            .replace("（", "(") \
            .replace("）", ")") \
            .replace("：", ":") \
            .strip() \
            .lower()

    def _visible_option_locator(self):
        return self.page.locator(
            ".sd-Select-common-item-3mSTZ, .sd-Menu-container-3HY1z, .option-label-p2B4XVc4Pn, "
            ".ud__select__dropdown .ud__select__list__item, .ud__select__dropdown .ud__select__list__item__content, "
            ".common-unmodeled-layer .phoenix-selectList__listItem, "
            ".common-unmodeled-layer [role=option], .common-unmodeled-layer li, "
            ".ud__select-dropdown .ud__select__list__item, .ud__select-dropdown [role=option], .ud__select-dropdown li, "
            "[class*='select-dropdown'] .ud__select__list__item, [class*='select-dropdown'] [role=option], "
            "[class*='select-dropdown'] li, .ant-select-dropdown .ant-select-item-option, "
            ".el-select-dropdown__item, [role=option]"
        )

    def _matching_visible_option(self, candidates):
        options = self._visible_option_locator()
        visible_options = []
        try:
            count = min(options.count(), 200)
        except PlaywrightError:
            return None
        for index in range(count):
            option = options.nth(index)
            try:
                if not option.is_visible(timeout=100):
                    continue
                text = option.inner_text(timeout=250).strip()
            except PlaywrightError:
                continue
            normalized = self._option_text(text)
            if normalized:
                visible_options.append((option, text, normalized))
        wanted = [(candidate, self._option_text(candidate)) for candidate in candidates]
        for candidate, normalized_wanted in wanted:
            for visible_index, (option, _text, normalized) in enumerate(visible_options):
                if normalized == normalized_wanted:
                    return option, candidate, visible_index
        for candidate, normalized_wanted in wanted:
            if len(normalized_wanted) < 2:
                continue
            for visible_index, (option, _text, normalized) in enumerate(visible_options):
                if normalized_wanted in normalized or normalized in normalized_wanted:
                    return option, candidate, visible_index
        return None

    def _focus_select_query(self, item):
        control_id = item.get("id") or ""
        try:
            locator = self.page.locator(f'[data-caa-id="{control_id}"]').first
            if locator.count() and locator.is_editable(timeout=200):
                locator.focus(timeout=1000)
                return True
        except PlaywrightError:
            pass
        return False

    def _type_query_into_select(self, item, value):
        control_id = item.get("id") or ""
        try:
            locator = self.page.locator(f'[data-caa-id="{control_id}"]').first
            if locator.count() and locator.is_editable(timeout=200):
                locator.fill(value, timeout=2000)
                return True
        except PlaywrightError:
            pass
        self._type_into_open_select(value)
        return False

    def _retained_custom_value_matches(self, item, candidates):
        control_id = item.get("id") or ""
        if not control_id:
            return False
        try:
            values = self.page.evaluate(
                """
id => {
  const visible = el => !!(el && (el.offsetWidth || el.offsetHeight || el.getClientRects().length));
  const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  if (!el) return [];
  const owner = el.closest(
    '.sd-Dropdown-container-282zZ,.sd-Input-container-3OoVt,.phoenix-select,.ud__select,' +
    '.atsx-select,.ant-select,.el-select,[class*="select"]'
  ) || el.closest('[role=combobox]') || el.parentElement || el;
  const values = [];
  if (el.tagName === 'SELECT') {
    values.push(...Array.from(el.selectedOptions || []).map(option => option.textContent || ''));
  }
  const queryBacked = owner !== el
    || el.getAttribute?.('role') === 'combobox'
    || el.hasAttribute?.('aria-autocomplete');
  if (!queryBacked && 'value' in el && el.value) values.push(el.value);
  for (const name of ['aria-valuetext', 'data-value', 'title']) {
    const value = el.getAttribute?.(name);
    if (value) values.push(value);
  }
  const selected = owner.querySelectorAll(
    '.sd-Input-display-value-1RTHN,[class*="display-value"],.phoenix-select__selected-item,' +
    '.ud__select__selected-value,.ant-select-selection-item,.ant-select-selection-selected-value,' +
    '.el-select__selected-item,[class*="selected-value"],[class*="selection-item"],.selected,[aria-selected=true]'
  );
  for (const node of Array.from(selected).filter(visible)) {
    const text = node.innerText || node.textContent || '';
    if (text) values.push(text);
  }
  return Array.from(new Set(values.map(value => String(value).trim()).filter(Boolean)));
}
""",
                control_id,
            )
        except PlaywrightError:
            return False
        actual = [self._option_text(value) for value in values]
        wanted = [self._option_text(value) for value in candidates if value]
        return any(
            expected and (expected == value or expected in value or value in expected)
            for expected in wanted
            for value in actual
        )

    def _select_candidates(self, value, item):
        label = item.get("displayLabel") or item.get("label") or ""
        path = item.get("path") or ""
        candidates = []
        def add(*values):
            for candidate in values:
                text = str(candidate or "").strip()
                if text and text not in candidates:
                    candidates.append(text)
        if path.endswith(".education_level") or label in {"最高学历"}:
            if value == "硕士":
                add("硕士研究生", "硕士")
            elif value == "博士":
                add("博士研究生", "博士")
        if path.endswith(".education_type") or label == "学历类型":
            if value == "海外及港澳台":
                add("海外及港澳台", "海外/港澳台", "境外及港澳台", "港澳台及海外")
        if path.endswith(".training_type") or label in {"学习形式", "培养方式", "培养类型"}:
            compact = value.replace(" ", "")
            if "统招" in compact and "全日制" in compact:
                add("统招全日制", "全日制统招")
            elif "统招" in compact and "非全日制" in compact:
                add("统招非全日制", "非全日制统招")
            elif "全日制" in compact:
                add("全日制")
            elif "非全日制" in compact:
                add("非全日制")
        if path.endswith(".degree") or label == "学历":
            if value in {"研究生", "硕士"}:
                add("硕士研究生", "研究生", "硕士")
            elif value == "本科":
                add("本科", "大学本科")
        if path.endswith(".rank"):
            compact = value.replace(" ", "")
            match = re.fullmatch(r"前(\d+)%", compact)
            if match:
                digits = match.group(1)
                add(f"前 {digits}%", f"前{digits}%")
        if path == "preferences.source":
            add(value, "招聘官网", "DJI官网", "官网", "校园招聘官网")
        elif path == "preferences.accept_city_adjustment":
            add(value, "是", "接受", "同意")
        elif path == "basic.current_country":
            add(value, "中国", "中国大陆", "中华人民共和国")
        elif path.endswith(".lab"):
            add(value, "否", "无", "没有")
        elif path == "basic.gender":
            add(value, "女")
        add(value)
        return candidates

    def _type_into_open_select(self, value):
        try:
            self.page.evaluate(
                """
value => {
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const layers = Array.from(document.querySelectorAll('.common-unmodeled-layer, .ant-select-dropdown, .el-select-dropdown, [class*="select-dropdown"]'))
    .filter(visible);
  const inputs = layers.flatMap(layer => Array.from(layer.querySelectorAll('input:not([type=hidden]), textarea')).filter(visible));
  const input = inputs[0] || null;
  if (!input || input.readOnly || input.disabled) return false;
  input.focus();
  const proto = input.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const descriptor = Object.getOwnPropertyDescriptor(proto, 'value');
  if (descriptor && descriptor.set) descriptor.set.call(input, value);
  else input.value = value;
  input.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: value }));
  input.dispatchEvent(new Event('change', { bubbles: true }));
  return true;
}
""",
                value,
            )
            time.sleep(0.35)
        except PlaywrightError:
            pass

    def _select_value_visible(self, visible_text, candidate, value):
        text = normalize(visible_text)
        wanted = normalize(value)
        option = normalize(candidate)
        if wanted and wanted in text:
            return True
        if option and option in text:
            return True
        if wanted in {"是", "否"} and option in text:
            return True
        return False

    def _click_compact_visible_option(self, text):
        point = self.page.evaluate(
            """
text => {
  const clean = value => String(value || '').replace(/\\s+/g, ' ').trim();
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const leaf = Array.from(document.querySelectorAll('body *'))
    .filter(visible)
    .find(el => {
      const value = clean(el.innerText || el.textContent || '');
      return value && value.length <= 40 && (value === text || value.includes(text) || text.includes(value));
    });
  if (!leaf) return null;
  const option = leaf.closest('.sd-Select-common-item-3mSTZ, .sd-Menu-container-3HY1z, .phoenix-selectList__listItem, .ud__select__list__item, .ant-select-item-option, .el-select-dropdown__item, [role=option], li') || leaf;
  const rect = option.getBoundingClientRect();
  return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
}
""",
            text,
        )
        if not point:
            return False
        if not self._safe_mouse_click(point["x"], point["y"]):
            return False
        time.sleep(0.45)
        return True

    def _fill_area_selector(self, item, value):
        if not self._click_item_control(item):
            return False
        province = "天津市" if "天津" in value else value
        district = "南开区" if "南开" in value else ""
        if not self._click_visible_text(province, ".common-unmodeled-layer .area-item-container", delay=0.45):
            return False
        if district:
            point = self.page.evaluate(
                """
district => {
  const clean = value => String(value || '').replace(/\\s+/g, ' ').trim();
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const item = Array.from(document.querySelectorAll('.common-unmodeled-layer .area-item-container'))
    .filter(visible)
    .find(el => clean(el.innerText || el.textContent || '') === district);
  if (!item) return null;
  const icon = item.querySelector('.icon-container') || item;
  const rect = icon.getBoundingClientRect();
  return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
}
""",
                district,
            )
            if not point:
                return False
            if not self._safe_mouse_click(point["x"], point["y"]):
                return False
            time.sleep(0.35)
        if not self._click_visible_text("确定", ".common-unmodeled-layer .button-container, .common-unmodeled-layer button, .common-unmodeled-layer span", delay=0.55):
            return False
        text = self._field_visible_text(item)
        return ("南开区" in text) or ("天津" in text and not district)

    def _fill_month_picker(self, item, value):
        date_text = full_date_with_first_day(value)
        if not date_text:
            return False
        year_text, month_text, day_text = date_text.split("-")
        target_year = int(year_text)
        target_month = int(month_text)
        target_day = int(day_text)
        ids = item.get("ids") or {}
        year_id = ids.get("year")
        month_id = ids.get("month")
        if year_id and month_id:
            if not self._fill_date_select_part(year_id, [str(target_year), f"{target_year}年"], expected=str(target_year)):
                return False
            if not self._fill_date_select_part(
                month_id,
                [f"{target_month}月", f"{target_month:02d}月", str(target_month), f"{target_month:02d}"],
                expected=str(target_month),
            ):
                return False
            day_id = ids.get("day")
            if day_id and not self._fill_date_select_part(
                day_id,
                [f"{target_day}日", f"{target_day:02d}日", str(target_day), f"{target_day:02d}"],
                expected=str(target_day),
            ):
                return False
            return True
        return False

    def _fill_date_select_part(self, control_id, candidates, expected=None):
        if not self._click_control_by_id(control_id):
            return False
        option_selector = (
            ".sd-Select-common-item-3mSTZ, .sd-Menu-container-3HY1z, .option-label-p2B4XVc4Pn, "
            ".common-unmodeled-layer .phoenix-selectList__listItem, "
            ".common-unmodeled-layer [role=option], .common-unmodeled-layer li, "
            ".ud__select-dropdown .ud__select__list__item, .ud__select-dropdown [role=option], .ud__select-dropdown li, "
            ".ant-select-dropdown .ant-select-item-option, .el-select-dropdown__item, "
            "[class*='select-dropdown'] [role=option], [class*='select-dropdown'] li, [role=option]"
        )
        for candidate in candidates:
            if self._click_visible_text(candidate, option_selector, delay=0.35):
                return self._date_select_part_matches(control_id, expected or candidate)
            if self._click_compact_visible_option(candidate):
                return self._date_select_part_matches(control_id, expected or candidate)
        self.page.keyboard.press("Escape")
        return False

    def _date_select_part_matches(self, control_id, expected):
        if expected is None:
            return True
        visible_text = self._control_visible_text_by_id(control_id)
        if not visible_text:
            return False
        text_match = re.search(r"\d{1,4}", normalize(visible_text))
        expected_match = re.search(r"\d{1,4}", normalize(expected))
        if text_match and expected_match:
            return int(text_match.group(0)) == int(expected_match.group(0))
        return normalize(expected) in normalize(visible_text)

    def _control_visible_text_by_id(self, control_id):
        return self.page.evaluate(
            """
id => {
  const clean = value => String(value || '').replace(/\\s+/g, ' ').trim();
  const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  if (!el) return '';
  const control = el.closest('.sd-Dropdown-container-282zZ, .sd-Input-container-3OoVt, .phoenix-select, .ud__select, .atsx-select, [class*="select"], [class*="picker"]') || el;
  return [control.innerText, control.textContent, el.value].map(clean).find(Boolean) || '';
}
""",
            control_id,
        )

    def _fill_checkbox(self, item, checked):
        point = self.page.evaluate(
            """
id => {
  const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  if (!el) return null;
  const box = el.closest('.phoenix-checkbox') || el;
  box.scrollIntoView({block: 'center', inline: 'center'});
  const input = box.querySelector('input[type=checkbox]') || el;
  const rect = box.getBoundingClientRect();
  return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2, checked: !!input.checked};
}
""",
            item.get("id"),
        )
        if not point:
            return False
        if bool(point.get("checked")) != bool(checked):
            if not self._safe_mouse_click(point["x"], point["y"]):
                return False
            time.sleep(0.25)
        return True

    def clear_form(self):
        self._require_page()
        self.log("正在清空网站自动解析内容。附件文件框不会被清空。")
        result = self.page.evaluate(CLEAR_FORM_JS)
        self.last_plan = []
        self.log(
            "已清空："
            f"文本 {result.get('text', 0)} 项，"
            f"下拉 {result.get('select', 0)} 项，"
            f"勾选 {result.get('check', 0)} 项，"
            f"可编辑区域 {result.get('editable', 0)} 项。"
        )
        if result.get("failed"):
            self.log(f"有 {len(result.get('failed', []))} 项未能清空，建议人工检查。")
        return result

    def clear_internship_descriptions(self):
        """Clear only visible internship-description controls."""
        self._require_page()
        fields = self.page.evaluate(SCAN_FIELDS_JS)
        fields = self._normalize_scanned_sections(self._coalesce_date_fields(fields))
        ids = [
            field.get("id")
            for field in fields
            if field.get("id")
            and self._section_name(field) == "internships"
            and any(
                token in (self._primary_label(field) or "")
                for token in ["工作内容", "工作职责", "职责描述", "实习内容", "工作描述", "描述", "内容"]
            )
            and field.get("type") in {"input", "text", "textarea"}
        ]
        result = self.page.evaluate(CLEAR_SELECTED_FIELDS_JS, ids) if ids else {"cleared": 0, "failed": []}
        self.last_plan = []
        self.log(f"已按显式要求清理实习描述：{result.get('cleared', 0)} 项；附件和其他字段未触碰。")
        if result.get("failed"):
            self.log(f"有 {len(result.get('failed', []))} 项实习描述未能清理，建议人工检查。")
        return result

    def confirm_manual_ready(self):
        self._require_page()
        state = self.page_state()
        self.log("已确认：登录/验证和申请表入口已就绪；附件不作为前置条件，现在可以直接扫描字段。")
        if not self._looks_like_application(state):
            self.log("提醒：当前页面不一定是申请表。如果扫描结果为空，请先在浏览器里打开申请表。")
        return {"status": "manual_ready", **state}

    def page_state(self):
        page = self._require_page()
        try:
            title = page.title()
        except PlaywrightError:
            title = ""
        text = ""
        control_count = 0
        file_count = 0
        try:
            text = page.locator("body").inner_text(timeout=3000)[:3000]
        except PlaywrightError:
            pass
        try:
            counts = page.evaluate("""
(() => ({
  controls: document.querySelectorAll('input:not([type=hidden]), textarea, select').length,
  files: document.querySelectorAll('input[type=file]').length
}))()
""")
            control_count = int(counts.get("controls", 0))
            file_count = int(counts.get("files", 0))
        except PlaywrightError:
            pass
        return {
            "url": page.url,
            "route": self._route(page.url),
            "title": title,
            "text": text,
            "controlCount": control_count,
            "fileCount": file_count,
        }

    def detach(self):
        """Disconnect Playwright while leaving the dedicated Chrome session alive."""
        if self.playwright:
            try:
                self.playwright.stop()
            except PlaywrightError:
                pass
            except Exception:
                pass
        self.browser = None
        self.context = None
        self.playwright = None
        self.page = None
        if self.browser_process and self.browser_process.poll() is not None:
            try:
                self.browser_process.wait(timeout=1)
            except (subprocess.TimeoutExpired, ChildProcessError):
                pass

    def close(self):
        """Close only this agent's exact dedicated browser profile."""
        session = self._read_session()
        endpoint = session.get("endpoint") or ""
        initial_pids = self._profile_process_pids()
        closed_via_cdp = False
        if endpoint and self._endpoint_ready(endpoint):
            try:
                self._start_playwright()
                if not self.browser:
                    self.browser = self.playwright.chromium.connect_over_cdp(
                        endpoint,
                        timeout=8000,
                    )
                self.browser.close()
                closed_via_cdp = True
            except Exception:
                closed_via_cdp = False
        self.detach()
        if closed_via_cdp:
            deadline = time.time() + 4
            while time.time() < deadline and self._profile_process_pids():
                time.sleep(0.1)
        remaining_pids = self._profile_process_pids()
        closed = len(initial_pids) if closed_via_cdp and not remaining_pids else 0
        if remaining_pids:
            closed += self._terminate_profile_processes()
        if self.browser_process:
            try:
                self.browser_process.wait(timeout=5)
            except (subprocess.TimeoutExpired, ChildProcessError):
                pass
            self.browser_process = None
        self._remove_session_file()
        self.browser_pid = None
        self.browser_started_at = None
        self.connection_mode = ""
        return closed

    def _require_page(self):
        if not self.page:
            raise RuntimeError("浏览器还没有打开。请先打开岗位链接。")
        return self.page

    def _looks_like_login(self, state):
        url = state.get("url", "") or ""
        parsed = urllib.parse.urlparse(url)
        path = (parsed.path or "").lower()
        if "/login" in path or "/signin" in path:
            return True
        text = state.get("text", "")[:1200]
        strong_login_markers = [
            "微信扫码登录",
            "扫码登录",
            "验证码",
            "短信验证",
            "忘记密码",
            "请输入验证码",
        ]
        if any(marker in text for marker in strong_login_markers):
            return True
        if any(token in path for token in ["/apply", "/application", "/resume"]):
            return False
        return any(marker in text for marker in ["请勾选隐私协议", "我已阅读并同意"])

    def _route(self, url):
        parsed = urllib.parse.urlparse(url or "")
        return (parsed.fragment or parsed.path or "").lower()

    def _looks_like_job_detail(self, state):
        route = state.get("route") or self._route(state.get("url"))
        url = state.get("url") or ""
        if any(token in route for token in ["/apply", "/application", "/resume", "form"]):
            return False
        route_match = (
            "/job/" in route
            or ("/detail" in route and "jobadid=" in url.lower())
            or ("jobs.feishu.cn" in url.lower() and "/position/" in route and route.endswith("/detail"))
        )
        if route_match:
            return True
        text = state.get("text") or ""
        detail_markers = ["职位描述", "岗位职责", "任职要求", "职位要求", "工作职责"]
        return state.get("controlCount", 0) < 3 and sum(marker in text for marker in detail_markers) >= 2

    def _looks_like_application(self, state):
        route = state.get("route") or self._route(state.get("url"))
        text = state.get("text") or ""
        if self._looks_like_job_detail(state):
            return False
        if any(token in route for token in ["/apply", "/application", "/resume", "candidate", "form"]):
            return True
        if state.get("controlCount", 0) < 3:
            return False
        return len(re.findall(r"(姓名|手机号|邮箱|教育经历|上传简历|必填|\*)", text)) >= 3

    def _dismiss_cookies(self):
        try:
            self.page.evaluate(DISMISS_COOKIES_JS)
        except PlaywrightError:
            pass

    def _click_apply_button(self, allow_ambiguous=False):
        try:
            candidates = self.page.evaluate(FIND_APPLY_BUTTONS_JS)
        except PlaywrightError:
            candidates = []
        for item in candidates[:6]:
            if not item.get("safe") and not allow_ambiguous:
                continue
            before = self.page.url
            before_state = self.page_state()
            before_pages = list(self.context.pages) if self.context else [self.page]
            try:
                if self._safe_mouse_click(item["x"], item["y"]):
                    self.log(f"点击申请入口：{item.get('text', '')[:40]}")
                    if self._wait_for_click_changed_page(before, before_pages, before_state):
                        return True
                else:
                    self.log(f"申请入口坐标不安全，改用元素定位点击：{item.get('text', '')[:40]}")
            except PlaywrightError:
                pass
            try:
                self.page.get_by_text(item.get("text", ""), exact=True).first.click(timeout=1500)
                self.log(f"再次尝试文本点击：{item.get('text', '')[:40]}")
                if self._wait_for_click_changed_page(before, before_pages, before_state):
                    return True
            except PlaywrightError:
                pass
            try:
                clicked = self.page.evaluate(
                    """id => {
  const el = document.querySelector(`[data-caa-apply-id="${CSS.escape(id)}"]`);
  if (!el) return false;
  const clickable = el.closest('button,a,[role=button]') || el;
  clickable.click();
  return true;
}""",
                    item.get("id", ""),
                )
                if clicked:
                    self.log(f"再次尝试 DOM 点击：{item.get('text', '')[:40]}")
                    if self._wait_for_click_changed_page(before, before_pages, before_state):
                        return True
            except PlaywrightError:
                pass
            self.log(f"申请入口点击未生效，继续尝试其他候选：{item.get('text', '')[:40]}")
        return False

    def _adopt_new_page(self, before_pages):
        if not self.context:
            return False
        for page in reversed(self.context.pages):
            if page in before_pages or page.is_closed():
                continue
            self.page = page
            try:
                page.wait_for_load_state("domcontentloaded", timeout=4000)
            except PlaywrightError:
                pass
            self.log(f"申请入口打开了新标签页，已切换控制：{page.url}")
            return True
        return False

    def _click_changed_page(self, before_url, before_pages=None, before_state=None):
        if before_pages is not None and self._adopt_new_page(before_pages):
            return True
        state = self.page_state()
        if state.get("url") != before_url:
            return True
        if self._looks_like_login(state) or self._looks_like_application(state):
            return True
        if before_state:
            before_fingerprint = (
                before_state.get("title"),
                before_state.get("text", "")[:2000],
                before_state.get("controlCount"),
            )
            current_fingerprint = (
                state.get("title"),
                state.get("text", "")[:2000],
                state.get("controlCount"),
            )
            return current_fingerprint != before_fingerprint
        return False

    def _wait_for_click_changed_page(self, before_url, before_pages=None, before_state=None, timeout=4000):
        deadline = time.time() + max(0, timeout) / 1000
        while time.time() < deadline:
            try:
                if self._click_changed_page(before_url, before_pages, before_state):
                    return True
            except PlaywrightError:
                pass
            time.sleep(0.1)
        return False

    def _expand_repeating_sections(self, resume):
        targets = [
            ("教育背景", max(0, len(resume.get("education") or []) - 1)),
            ("实习经历", max(0, len(resume.get("internships") or []) - 1)),
            ("项目经历", max(0, len(resume.get("projects") or []) - 1)),
            ("获奖经历", max(0, len(resume.get("awards") or []) - 1)),
        ]
        expanded = []
        for label, max_clicks in targets:
            clicks = 0
            for _ in range(min(max_clicks, 8)):
                clicked = self._click_add_section(label)
                if not clicked:
                    break
                clicks += 1
                time.sleep(0.45)
            if clicks:
                expanded.append(f"{label}+{clicks}")
        return expanded

    def _build_plan(self, fields, resume):
        plan = []
        used_paths = set()
        counters = {}
        signature_counts = {}
        locator_counts = {}
        fields = self._coalesce_date_fields(fields)
        fields = self._normalize_scanned_sections(fields)
        if any(self._portfolio_page_signal(field) for field in fields):
            counters["portfolio.__page_has_explicit_field"] = 1
        for field in fields:
            action = "review"
            blocked_reason = self._blocked_autofill_reason(field)
            reason = blocked_reason or "未匹配到简历字段"
            match = None if blocked_reason else self._best_match_for_field(field, resume, used_paths, counters)
            value = ""
            path = ""
            if blocked_reason:
                action = "skip"
            if blocked_reason:
                pass
            elif field.get("manual") and not match:
                reason = field.get("manualReason") or "复杂控件，建议人工处理"
            elif match:
                path, value, score = match
                if value:
                    if field.get("manual"):
                        if self._verified_custom_fill_allowed(field, path):
                            used_paths.add(path)
                            action = "fill"
                            reason = "稳定事实已匹配，将通过候选提交并按可见值验证"
                        else:
                            reason = f"匹配到 {path}，但{field.get('manualReason') or '复杂控件'}"
                    elif field.get("type") == "date_group" and not self._date_value_is_fillable(value):
                        reason = f"匹配到 {path}，但日期值“{value}”需要人工确认"
                    else:
                        used_paths.add(path)
                        action = "fill"
                        if field.get("manual"):
                            reason = "匹配成功，将尝试处理单选/复选/自定义控件"
                        else:
                            reason = "匹配成功" if score >= 4 else "弱匹配，填写后请检查"
                else:
                    reason = f"匹配到 {path}，但简历库没有值"
            plan.append({
                "id": field.get("id"),
                "ids": field.get("ids"),
                "label": field.get("label") or field.get("context") or "未识别字段",
                "displayLabel": self._primary_label(field) or field.get("label") or "未识别字段",
                "rawLabel": field.get("label") or field.get("context") or "",
                "type": field.get("type"),
                "required": field.get("required"),
                "options": field.get("options", []),
                "path": path,
                "value": value,
                "action": action,
                "reason": reason,
                "primaryLabel": self._primary_label(field),
                "section": self._section_name(field),
                "cardIndex": field.get("cardIndex"),
                "recordIdentity": self._record_identity(path, resume),
                "signature": self._field_signature(field, signature_counts),
                "locatorKey": self._field_locator_key(field, locator_counts),
                "mokahrTitle": field.get("mokahrTitle") or "",
                "manual": bool(field.get("manual")),
                "manualReason": field.get("manualReason") or "",
                "hotjobControl": field.get("hotjobControl") or "",
                "zhiyeControl": field.get("zhiyeControl") or "",
            })
        self._apply_project_link_policy(plan, resume)
        return plan

    def _verified_custom_fill_allowed(self, field, path):
        if self._zhiye_auto_fill_allowed(field, path):
            return True
        reason = str(field.get("manualReason") or "")
        if "自定义" not in reason and not field.get("hotjobControl"):
            return False
        # These are stable resume facts whose query-backed widgets have a
        # deterministic candidate-selection and retained-value contract.
        return bool(
            re.fullmatch(r"education\.\d+\.(school|major)", str(path or ""))
        )

    def _zhiye_auto_fill_allowed(self, field, path):
        """Allow stable, source-backed zhiye widgets into the normal fill pass.

        Dates remain governed by the explicit experience-date confirmation flag;
        this method only removes the old blanket manual downgrade for stable
        personal and repeated-record controls.
        """
        if not self._is_zhiye_page():
            return False
        label = self._primary_label(field)
        if field.get("zhiyeControl") == "choice":
            return path in {"basic.gender", "basic.marital_status"}
        if path.startswith("basic.") or path.startswith("preferences."):
            return path != "basic.wechat"
        if path.startswith("education."):
            return not path.endswith((".start_date", ".end_date"))
        if path.startswith(("languages.", "family_members.", "certificates.")):
            return True
        if path.startswith("projects."):
            return label not in {"开始时间", "结束时间", "至今"}
        if path.startswith("internships."):
            return not path.endswith((".start_date", ".end_date"))
        return False

    def _apply_project_link_policy(self, plan, resume):
        """Prefer a project-link field; otherwise append the repository URL to its description."""
        has_project_link_field = any(
            item.get("section") == "projects"
            and any(token in (item.get("displayLabel") or "") for token in ["项目链接", "项目地址", "项目网址"])
            for item in plan
        )
        if has_project_link_field:
            return
        projects = resume.get("projects") or []
        for item in plan:
            match = re.fullmatch(r"projects\.(\d+)\.description", item.get("path") or "")
            fallback_description = (
                item.get("section") == "projects"
                and item.get("path") == "portfolio.description"
                and item.get("action") == "fill"
            )
            if (not match and not fallback_description) or item.get("action") != "fill":
                continue
            if fallback_description:
                link = (
                    value_to_string(get_path(resume, "portfolio.link"))
                    or value_to_string(get_path(resume, "links.portfolio"))
                )
            else:
                index = int(match.group(1))
                if index >= len(projects):
                    continue
                link = value_to_string(projects[index].get("link"))
            if not link:
                continue
            description = (item.get("value") or "").rstrip()
            if link in description:
                # A resume may already mention a URL as an "online demo".
                # The form policy is deliberately uniform: expose every project
                # URL as a link when the platform has no dedicated link control.
                description = re.sub(
                    rf"在线演示[：:]\s*{re.escape(link)}",
                    f"链接：{link}",
                    description,
                )
                if f"链接：{link}" not in description:
                    description = f"{description}\n链接：{link}"
            else:
                description = f"{description}\n链接：{link}"
            item["value"] = description
            item["reason"] = "匹配成功；页面无独立项目链接字段，已将链接写入描述"

    @staticmethod
    def _record_identity(path, resume):
        match = re.fullmatch(r"internships\.(\d+)\.description", str(path or ""))
        if not match:
            return {}
        index = int(match.group(1))
        records = resume.get("internships") or []
        if index >= len(records) or not isinstance(records[index], dict):
            return {}
        record = records[index]
        return {
            "company": value_to_string(record.get("company")),
            "title": value_to_string(record.get("title")),
        }

    def _normalize_scanned_sections(self, fields):
        normalized = []
        active_section = ""
        personal_labels = {
            "推荐码", "姓名", "性别", "身高", "出生日期", "籍贯", "手机号", "邮箱",
            "毕业时间", "意向岗位", "意向工作地点",
        }
        education_labels = {
            "学校名称", "学校", "请输入就读学校", "专业名称", "请输入专业名称", "专业",
            "学历", "学位", "院系", "学院", "学院名称", "是否最高学历", "是否第一学历",
            "学习形式", "成绩排名", "高考成绩", "专业技能",
        }
        internship_labels = {
            "实习单位", "实习公司", "实习岗位", "实习职位",
            "单位名称", "公司名称", "工作单位", "职位名称", "岗位名称", "职位", "职务",
            "至今", "离职原因", "工作内容", "工作职责描述", "职责描述", "实习内容", "工作描述",
        }
        work_labels = {
            "单位名称", "公司名称", "工作单位", "职位名称", "岗位名称", "职位", "职务",
            "至今", "离职原因", "工作内容", "工作职责描述", "职责描述", "工作描述",
        }
        campus_labels = {"校内职务", "在校职务", "校园经历", "在校经历", "学生工作", "社团经历", "组织经历"}
        project_labels = {"项目名称", "项目角色", "担任角色", "项目描述", "项目内容"}
        award_labels = {"奖项名称", "获奖名称", "奖励名称", "奖项", "荣誉", "获奖时间", "奖励时间"}

        for raw in fields:
            field = dict(raw)
            label = self._primary_label(field)
            section = field.get("section") or ""
            if (self._is_zhiye_page() or self._is_hotjob_page() or self._is_feishu_page()) and section in {
                "personal", "education", "languages", "work", "projects",
                "campus", "certificates", "awards", "family", "attachments",
                "preferences", "honors", "publications", "internships",
                "skills", "hobbies", "self_evaluation", "portfolio",
            }:
                # Platform scanners already found the owning module/card.
                # Do not reclassify family.name as personal.name or project.role
                # as internship.title based on a generic label.
                active_section = section
                field["section"] = section
                normalized.append(field)
                continue
            if label in personal_labels:
                active_section = "personal"
                section = "personal"
            elif label in education_labels:
                active_section = "education"
                section = "education"
            elif label in campus_labels:
                active_section = "campus"
                section = "campus"
            elif label == "工作职责描述" and active_section == "work":
                active_section = "work"
                section = "work"
            elif active_section == "work" and label in work_labels:
                active_section = "work"
                section = "work"
            elif section == "work" and label in work_labels:
                active_section = "work"
                section = "work"
            elif label in internship_labels:
                active_section = "internships"
                section = "internships"
            elif label in project_labels:
                active_section = "projects"
                section = "projects"
            elif label in award_labels:
                active_section = "awards"
                section = "awards"
            elif label in {"开始时间", "结束时间", "开始日期", "结束日期"} and active_section in {
                "education", "internships", "work", "projects", "awards"
            }:
                section = active_section
            elif label in {"自我评价", "自我介绍", "个人总结"}:
                active_section = "self_evaluation"
                section = "self_evaluation"
            elif section in {"education", "internships", "work", "campus", "projects", "awards", "self_evaluation"}:
                active_section = section

            field["section"] = section
            normalized.append(field)
        return normalized

    def _field_signature(self, field, counts):
        primary = self._primary_label(field) or "未识别字段"
        section = self._section_name(field) or "general"
        field_type = field.get("type") or ""
        base = f"{section}|{primary}|{field_type}"
        index = counts.get(base, 0)
        counts[base] = index + 1
        return f"{base}|{index}"

    def _field_locator_key(self, field, counts):
        """Return a re-render-safe key, preferring a real repeated-card index."""
        primary = self._primary_label(field) or "未识别字段"
        section = self._section_name(field) or "general"
        field_type = field.get("type") or ""
        card_index = field.get("cardIndex")
        if card_index is not None and section in {
            "education", "internships", "work", "projects", "awards", "family"
        }:
            base = f"{section}|card:{int(card_index)}|{primary}|{field_type}"
        else:
            base = f"{section}|occurrence|{primary}|{field_type}"
        slot = counts.get(base, 0)
        counts[base] = slot + 1
        return f"{base}|{slot}"

    def _date_value_is_fillable(self, value):
        text = str(value or "").strip()
        if not text or any(token in text for token in ["至今", "现在", "待确认", "选到"]):
            return False
        return bool(re.search(r"\d{4}", text))

    def _coalesce_date_fields(self, fields):
        coalesced = []
        index = 0
        while index < len(fields):
            first = fields[index]
            first_label = normalize(first.get("label") or first.get("context"))
            if self._is_date_part(first_label, "year"):
                parts = {"year": first}
                cursor = index + 1
                if cursor < len(fields) and self._is_date_part(normalize(fields[cursor].get("label") or fields[cursor].get("context")), "month"):
                    parts["month"] = fields[cursor]
                    cursor += 1
                    if cursor < len(fields) and self._is_date_part(normalize(fields[cursor].get("label") or fields[cursor].get("context")), "day"):
                        parts["day"] = fields[cursor]
                        cursor += 1
                    context = " ".join(part.get("context", "") for part in parts.values())
                    section = next((part.get("section") for part in parts.values() if part.get("section")), "")
                    card_indexes = {
                        part.get("cardIndex") for part in parts.values()
                        if part.get("cardIndex") is not None
                    }
                    label = self._date_group_label(context)
                    coalesced.append({
                        "id": "|".join(part["id"] for part in parts.values()),
                        "ids": {name: part["id"] for name, part in parts.items()},
                        "tag": "group",
                        "type": "date_group",
                        "label": label,
                        "context": f"{label} {context}",
                        "section": section,
                        "cardIndex": next(iter(card_indexes)) if len(card_indexes) == 1 else None,
                        "required": any(part.get("required") for part in parts.values()),
                        "options": [],
                        "manual": False,
                    })
                    index = cursor
                    continue
            coalesced.append(first)
            index += 1
        return coalesced

    def _is_date_part(self, label, part):
        if part == "year":
            return label in {"年", "年份", "开始年", "结束年"} or label.endswith(" 年")
        if part == "month":
            return label in {"月", "月份", "开始月", "结束月"} or label.endswith(" 月")
        return label in {"日", "日期", "开始日", "结束日"} or label.endswith(" 日")

    def _date_group_label(self, context):
        text = normalize(context)
        if "出生" in text or "生日" in text:
            return "出生日期"
        if any(token in text for token in ["毕业", "结束", "止"]):
            return "结束日期"
        if any(token in text for token in ["入学", "开始", "起"]):
            return "开始日期"
        return "日期"

    def _portfolio_page_signal(self, field):
        text = self._portfolio_text(field)
        return any(token in text for token in ["作品集", "作品链接", "作品附件", "作品名称", "作品描述", "portfolio"])

    def _portfolio_text(self, field):
        return normalize(" ".join(
            part for part in [field.get("label") or "", field.get("context") or ""]
            if part
        ))

    def _portfolio_link_path(self, resume):
        if value_to_string(get_path(resume, "portfolio.link")):
            return "portfolio.link"
        if value_to_string(get_path(resume, "links.portfolio")):
            return "links.portfolio"
        return "portfolio.link"

    def _portfolio_context_enabled(self, field, counters):
        text = self._portfolio_text(field)
        if any(token in text for token in ["作品集", "作品链接", "作品附件", "作品名称", "作品描述", "portfolio"]):
            return True
        return bool(counters.get("portfolio.__page_has_explicit_field")) and self._section_name(field) == "attachments"

    def _match_portfolio_field(self, field, resume, counters):
        portfolio = resume.get("portfolio") or {}
        if not portfolio:
            return None
        label = self._primary_label(field)
        text = self._portfolio_text(field)
        explicit_context = self._portfolio_context_enabled(field, counters)
        projects = resume.get("projects") or []
        card_index = field.get("cardIndex")
        is_project_fallback = (
            self._section_name(field) == "projects"
            and not counters.get("portfolio.__page_has_explicit_field")
            and card_index is not None
            and int(card_index) == len(projects)
        )
        if is_project_fallback:
            if label in {"项目名称", "名称"}:
                return (
                    "portfolio.fallback_project_name",
                    value_to_string(get_path(resume, "portfolio.fallback_project_name")),
                    14,
                )
            if any(token in label for token in ["项目链接", "项目地址", "项目网址"]):
                path = self._portfolio_link_path(resume)
                return (path, value_to_string(get_path(resume, path)), 14)
            if any(token in label for token in ["项目描述", "项目内容", "项目成果", "描述", "内容"]):
                return (
                    "portfolio.description",
                    value_to_string(get_path(resume, "portfolio.description")),
                    14,
                )
        if field.get("type") == "file" and (
            any(token in text for token in ["作品", "portfolio"])
            or (explicit_context and self._section_name(field) == "attachments")
        ):
            return ("portfolio.attachment_path", value_to_string(get_path(resume, "portfolio.attachment_path")), 12)
        if (
            any(token in label for token in ["作品链接", "作品集链接"])
            or ("附件链接" in label and explicit_context)
            or ("portfolio" in text and "link" in text)
        ):
            path = self._portfolio_link_path(resume)
            return (path, value_to_string(get_path(resume, path)), 12)
        if any(token in label for token in ["作品集标题", "作品集名称"]):
            return ("portfolio.title", value_to_string(get_path(resume, "portfolio.title")), 12)
        if any(token in label for token in ["作品描述", "作品介绍", "作品说明", "作品集描述", "作品集介绍"]):
            return ("portfolio.description", value_to_string(get_path(resume, "portfolio.description")), 12)
        if any(token in label for token in ["作品名称", "作品标题"]) or (explicit_context and label in {"标题", "名称"}):
            item_index = counters.get("portfolio.items.title", 0)
            path = f"portfolio.items.{item_index}.title"
            counters["portfolio.items.title"] = item_index + 1
            return (path, value_to_string(get_path(resume, path)), 10)
        if explicit_context and label in {"描述", "内容", "介绍", "说明"}:
            item_index = counters.get("portfolio.items.description", 0)
            item_path = f"portfolio.items.{item_index}.description"
            item_value = value_to_string(get_path(resume, item_path))
            if item_value:
                counters["portfolio.items.description"] = item_index + 1
                return (item_path, item_value, 10)
            return ("portfolio.description", value_to_string(get_path(resume, "portfolio.description")), 8)
        return None

    def _best_match_for_field(self, field, resume, used_paths, counters):
        portfolio = self._match_portfolio_field(field, resume, counters)
        if portfolio and portfolio[0] not in used_paths:
            return portfolio
        direct = self._direct_match(field, resume)
        if direct and self._section_path_is_safe(field, direct[0]) and direct[0] not in used_paths:
            return direct
        repeated = self._match_repeated_field(field, resume, counters)
        if repeated:
            if self._section_path_is_safe(field, repeated[0]) and repeated[0] not in used_paths:
                return repeated
            # An exact repeated-field label must never fall through to fuzzy
            # context matching after its intended source path was consumed.
            # That previously mapped a second “获奖描述” to awards.N.date and
            # a second GPA field to education.N.degree.
            return None
        if self._is_generic_field(field):
            return None
        # Page-wide ancestor context frequently contains neighbouring labels and
        # already selected values (notably on Mokahr).  Matching against that
        # blob can turn “外语水平” into a graduation date or a consent question
        # into an internship company.  Only the control's own visible label may
        # participate in the generic fallback.
        fallback = self._best_match(self._primary_label(field), resume, used_paths)
        if fallback and self._section_path_is_safe(field, fallback[0]):
            return fallback
        return None

    def _section_path_is_safe(self, field, path):
        section = self._section_name(field)
        allowed_prefixes = {
            "education": ("education.",),
            "internships": ("internships.",),
            "work": ("work.",),
            "projects": ("projects.",),
            "awards": ("awards.",),
            "campus": ("campus_experiences.",),
            "languages": ("languages.", "language_summary"),
            "self_evaluation": ("product_self_evaluation",),
            "family": ("family_members.",),
            "certificates": ("certificates.",),
            "preferences": ("preferences.",),
            "skills": ("skills.",),
            "hobbies": ("basic.hobbies",),
        }
        prefixes = allowed_prefixes.get(section)
        if section == "work" and self.internships_fallback_to_work():
            return path.startswith("work.") or path.startswith("internships.")
        return not prefixes or path.startswith(prefixes)

    def _is_generic_field(self, field):
        label = normalize(field.get("label") or "")
        primary = normalize(self._primary_label(field) or "")
        if primary in {"期望城市", "期望薪资", "招聘信息获取渠道"}:
            return False
        return label in {
            "请选择", "内容", "描述", "名称", "日期", "时间", "起止时间",
            "年", "月", "日", "未识别字段",
        }

    def _blocked_autofill_reason(self, field):
        label = self._primary_label(field)
        section = self._section_name(field)
        if section == "work" and not self.internships_fallback_to_work():
            return "工作经历不自动用实习/校园经历填充；如需填写请人工确认"
        if section == "projects" and not field.get("required") and (
            label in {"项目角色", "担任角色", "起止时间", "开始时间", "结束时间"}
            or any(token in label for token in ["项目角色", "项目时间"])
        ):
            return "项目角色/时间非必填，按用户规则留空"
        if any(token in label for token in ["其他意向职位", "其他意向岗位", "其他职位", "其他岗位"]):
            return "其他意向职位默认不填写"
        if any(token in label for token in ["推荐码", "内推码"]):
            return "推荐码默认不填写"
        if any(token in label for token in ["赛事", "比赛"]):
            return "赛事经验默认为无，不自动填写"
        if any(token in label for token in ["作品链接", "作品集链接", "作品描述", "作品介绍", "作品说明", "作品集描述"]):
            return ""
        if "附件链接" in label and self._portfolio_page_signal(field):
            return ""
        if (
            any(token in label for token in ["论文", "期刊", "附件链接", "作品", "成果"])
            and "作品链接" not in label
            and not (section == "projects" and label in {"项目成果", "项目描述", "项目内容"})
        ):
            return "论文/附件/成果类字段不自动填写"
        if "离职原因" in label:
            return "离职原因不等于经历描述，默认不填写"
        if label in {"至今", "同步更新在线简历"}:
            return "该勾选项需要人工确认"
        if any(token in label for token in ["补充说明", "自我描述"]):
            return "补充说明/自我描述先人工确认"
        return ""

    def _direct_match(self, field, resume):
        label = self._primary_label(field)
        direct_rules = [
            ("basic.birth_date", ["出生日期", "出生年月", "生日"]),
            ("basic.height", ["身高"]),
            ("basic.native_place", ["籍贯"]),
            ("basic.graduation_date", ["毕业时间", "毕业日期", "预计毕业"]),
            ("basic.phone", ["请输入手机号", "手机号", "手机号码"]),
            ("basic.current_country", ["当前所在国家", "所在国家", "国家/地区", "国家"]),
            ("basic.current_city", ["现居住地", "当前城市", "所在城市"]),
            ("basic.nationality", ["国籍"]),
            ("basic.gaokao_origin", ["生源地"]),
            ("basic.ethnicity", ["民族"]),
            ("basic.political_status", ["政治面貌"]),
            ("basic.marital_status", ["婚否", "婚姻状况"]),
            ("education.0.location", ["最高学历学校所在地"]),
            ("preferences.source", ["招聘信息来源", "招聘信息获取渠道", "信息获取渠道", "信息来源", "获知渠道", "从何处获知", "从哪些渠道了解到", "了解到该岗位招聘信息"]),
            ("preferences.accept_city_adjustment", ["是否接受意向城市调剂", "是否接受城市调剂", "城市调剂", "地点调剂"]),
            ("preferences.target_role", ["意向岗位", "应聘岗位", "申请岗位"]),
            ("preferences.target_cities", ["意向工作地点", "意向城市", "工作地点", "期望城市"]),
            ("preferences.expected_salary", ["期望薪资", "薪资要求"]),
            ("education.0.education_level", ["最高学历"]),
            ("language_summary", ["语言证书及成绩", "语言能力", "外语能力", "外语水平"]),
            ("basic.email", ["邮箱", "电子邮件"]),
            ("basic.name", ["姓名", "真实姓名"]),
            ("basic.gender", ["性别"]),
        ]
        for path, keywords in direct_rules:
            if any(normalize(keyword) in label for keyword in keywords):
                value = value_to_string(get_path(resume, path))
                if path == "basic.height":
                    match = re.search(r"\d+(?:\.\d+)?", value)
                    value = match.group(0) if match else value
                return (path, value, 12)
        return None

    def _primary_label(self, field):
        raw = normalize(field.get("label") or "")
        if not raw:
            raw = normalize(field.get("context") or "")
        tokens = [token for token in raw.split(" ") if token]
        if tokens:
            if tokens[0] in {"请选择", "请输入"} and len(tokens) > 1:
                return tokens[1]
            if len(tokens) > 1 and tokens[0] == tokens[1]:
                return tokens[0]
            # DJI labels often look like: "请选择 字段名 字段名 上一个字段..."
            if tokens[0] in {"请选择", "请输入"}:
                return tokens[1] if len(tokens) > 1 else tokens[0]
            return tokens[0]
        return raw

    def _section_name(self, field):
        if field.get("section"):
            return field.get("section")
        text = normalize(field.get("context") or "")
        checks = [
            ("education", ["教育经历", "教育背景", "学校名称", "就读学校"]),
            ("campus", ["校园经历", "在校经历", "社团经历", "学生工作"]),
            ("internships", ["实习经历", "实习经验", "实习公司", "实习内容"]),
            ("work", ["工作经历", "工作经验", "公司名称", "工作职责"]),
            ("projects", ["项目经验", "项目经历", "项目名称", "项目描述"]),
            ("awards", ["获奖经历", "奖项", "荣誉"]),
            ("languages", ["语言能力", "语言证书", "外语能力"]),
            ("self_evaluation", ["自我评价", "自我介绍", "个人总结"]),
        ]
        for name, keywords in checks:
            if any(keyword in text for keyword in keywords):
                return name
        return ""

    def _match_repeated_field(self, field, resume, counters):
        label = self._primary_label(field)
        section = self._section_name(field)
        field_type = field.get("type")
        candidates = []
        compact_label = re.sub(r"\s+", "", str(label or ""))
        if any(token in compact_label for token in [
            "服从公司分配", "是否接受调剂", "是否接收工作地点调剂",
            "招聘信息来源", "招聘信息获取渠道", "信息获取渠道",
        ]):
            return None
        if label == "起止时间" and section in {"education", "internships", "projects", "awards"}:
            synthetic = dict(field)
            synthetic["type"] = "date_group"
            return self._value_for_repeated_key(section, resume, counters, synthetic)
        if field_type == "date_group":
            if "出生" in label or "生日" in label:
                return self._value_for_repeated_key("basic.birth_date", resume, counters, field)
            if section in {"education", "internships", "projects", "awards"}:
                return self._value_for_repeated_key(section, resume, counters, field)
            candidates = [("basic.birth_date", ["出生", "生日"])]
        else:
            candidates = self._repeated_candidates_for_label(label, section)
        for key, keywords in candidates:
            if any(normalize(keyword) in label for keyword in keywords):
                return self._value_for_repeated_key(key, resume, counters, field)
        return None

    def _repeated_candidates_for_label(self, label, section):
        if (
            section == "self_evaluation"
            or any(token in label for token in ["自我评价", "自我介绍", "个人总结"])
            or (section == "personal" and "评价内容" in label)
        ):
            return [("product_self_evaluation", ["自我评价", "自我介绍", "个人总结", "评价内容"])]
        if "学历类型" in label:
            return [("education.education_type", ["学历类型"])]
        if any(token in label for token in ["学习形式", "培养方式", "培养类型"]):
            return [("education.training_type", ["学习形式", "培养方式", "培养类型"])]
        if "排名" in label:
            return [("education.rank", ["排名", "成绩排名"])]
        if "院系" in label or "学院" in label:
            return [("education.college", ["院系", "学院"])]
        if "实验室" in label:
            return [("education.lab", ["实验室", "是否有实验室经历"])]
        education = [
            ("education.school", ["学校", "院校", "就读学校", "毕业院校"]),
            ("education.college", ["院系", "学院"]),
            ("education.major", ["专业"]),
            ("education.education_level", ["学历"]),
            ("education.education_type", ["学历类型"]),
            ("education.training_type", ["学习形式", "培养方式", "培养类型"]),
            ("education.degree", ["学位"]),
            ("education.start_date", ["开始时间", "入学时间", "开始日期"]),
            ("education.end_date", ["结束时间", "毕业时间", "结束日期"]),
            ("education.gpa", ["gpa", "绩点"]),
            ("education.rank", ["排名"]),
            ("education.lab", ["实验室", "是否有实验室经历"]),
            ("education.campus_role", ["担任职务", "校内职务"]),
        ]
        internships = [
            ("internships.company", ["公司名称", "公司", "工作单位", "实习公司"]),
            ("internships.company", ["单位名称", "单位"]),
            ("internships.title", ["职位名称", "岗位名称", "职位", "职务"]),
            ("internships.type", ["工作性质", "实习性质"]),
            ("internships.start_date", ["开始时间", "开始日期"]),
            ("internships.end_date", ["结束时间", "结束日期"]),
            ("internships.description", ["工作内容", "工作职责", "职责描述", "实习内容", "工作描述", "描述", "内容"]),
        ]
        projects = [
            ("projects.name", ["项目名称"]),
            ("projects.role", ["项目角色", "担任角色", "职务"]),
            ("projects.link", ["项目链接", "项目地址", "项目网址", "project link", "project url"]),
            ("projects.description", ["项目描述", "项目内容", "项目成果", "描述", "内容"]),
        ]
        awards = [
            ("awards.name", ["奖项名称", "获奖名称", "奖励名称", "获奖项", "奖项", "荣誉", "名称"]),
            ("awards.date", ["获奖时间", "奖励时间", "时间", "日期"]),
            ("awards.level", ["获奖级别", "奖项级别", "奖励级别", "级别"]),
            ("awards.description", ["奖项描述", "获奖描述", "描述", "内容"]),
        ]
        family = [
            ("family_members.name", ["姓名"]),
            ("family_members.relationship", ["与本人关系", "关系"]),
            ("family_members.phone", ["联系电话", "联系手机"]),
            ("family_members.employer", ["工作单位", "工作单位名称"]),
            ("family_members.occupation", ["职业", "职位", "职务"]),
            ("family_members.political_status", ["政治面貌"]),
        ]
        certificates = [
            ("certificates", ["证书名称"]),
        ]
        languages = [
            ("languages.cet4", ["cet-4", "cet4", "大学英语四级", "英语四级", "四级"]),
            ("languages.cet6", ["cet-6", "cet6", "大学英语六级", "英语六级", "六级"]),
            ("languages.ielts", ["ielts", "雅思"]),
            ("language_summary", ["语言证书及成绩", "语言能力", "外语能力"]),
        ]
        if section == "languages" or "语言" in label or "外语" in label or "英语" in label:
            return languages
        if section == "awards" or any(token in label for token in ["获奖", "奖项", "荣誉", "奖励"]):
            return awards
        if section == "projects":
            return projects
        if section == "internships":
            return internships
        if section == "work":
            return internships if self.internships_fallback_to_work() else []
        if section == "campus":
            return [
                ("campus_experiences.organization", ["组织/团体名称", "组织名称", "团体名称", "组织", "团体"]),
                ("campus_experiences.title", ["担任职务", "职务", "职位名称"]),
                ("campus_experiences.start_date", ["开始时间", "开始日期"]),
                ("campus_experiences.end_date", ["结束时间", "结束日期"]),
                ("campus_experiences.description", ["职责和成就", "职责", "成就", "描述", "内容"]),
            ]
        if section == "family":
            return family
        if section == "certificates":
            return certificates
        if section == "education":
            return education
        return []

    def _value_for_repeated_key(self, key, resume, counters, field):
        if key == "basic.birth_date":
            return ("basic.birth_date", value_to_string(get_path(resume, "basic.birth_date")), 8)
        if key == "awards" and field.get("type") == "date_group":
            counter_key = "awards.date"
            item_index = counters.get(counter_key, 0)
            path = f"awards.{item_index}.date"
            counters[counter_key] = item_index + 1
            return (path, value_to_string(get_path(resume, path)), 8)
        if key in {"education", "internships", "projects", "awards", "campus_experiences"} and field.get("type") == "date_group":
            phase_key = f"{key}.__date_phase"
            index_key = f"{key}.__date_index"
            phase = counters.get(phase_key, 0)
            item_index = counters.get(index_key, 0)
            attr = "start_date" if phase % 2 == 0 else "end_date"
            path = f"{key}.{item_index}.{attr}"
            counters[phase_key] = phase + 1
            if attr == "end_date":
                counters[index_key] = item_index + 1
            return (path, value_to_string(get_path(resume, path)), 8)
        if key == "language_summary":
            return (key, value_to_string(get_path(resume, key)), 8)
        if key in {"summary", "product_self_evaluation", "bank_self_evaluation"}:
            return (key, value_to_string(get_path(resume, key)), 8)
        if key == "certificates":
            if (self._is_zhiye_page() or self._is_hotjob_page()) and field.get("cardIndex") is not None:
                item_index = int(field.get("cardIndex") or 0)
            else:
                item_index = counters.get("certificates", 0)
                counters["certificates"] = item_index + 1
            path = f"certificates.{item_index}"
            return (path, value_to_string(get_path(resume, path)), 8)
        collection, attr = key.split(".", 1)
        if collection == "languages":
            path = key
            return (path, value_to_string(get_path(resume, path)), 8)
        counter_key = f"{collection}.{attr}"
        has_stable_card_index = (
            (self._is_zhiye_page() or self._is_hotjob_page() or self._is_feishu_page() or self._is_mokahr_page())
            and field.get("cardIndex") is not None
        )
        if has_stable_card_index:
            item_index = int(field.get("cardIndex") or 0)
        else:
            item_index = counters.get(counter_key, 0)
        path = f"{collection}.{item_index}.{attr}"
        if not has_stable_card_index:
            counters[counter_key] = item_index + 1
        return (path, value_to_string(get_path(resume, path)), 8)

    def _best_match(self, context, resume, used_paths):
        normalized_context = normalize(context)
        best = None
        for path, labels in FIELD_RULES:
            if path in used_paths:
                continue
            value = value_to_string(get_path(resume, path))
            if not value or value in {"待填写", "无", "none", "None"}:
                continue
            score = 0
            for label in labels:
                normalized_label = normalize(label)
                if not normalized_label:
                    continue
                if normalized_context == normalized_label:
                    score += 8
            if score and (not best or score > best[2]):
                best = (path, value, score)
        return best


DISMISS_COOKIES_JS = """
(() => {
  const visible = el => {
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const texts = ['好的', '同意', '接受', 'OK', 'Ok', 'ok', 'Accept', 'I agree'];
  const bodyText = document.body.innerText || '';
  const pageHasCookieNotice = /cookie|cookies|隐私政策与cookies政策|招聘隐私政策|privacy/i.test(bodyText);
  const elements = [
    ...Array.from(document.querySelectorAll('button,a,[role=button]')),
    ...Array.from(document.querySelectorAll('div,span'))
  ];
  const seen = new Set();
  for (const el of elements) {
    if (seen.has(el)) continue;
    seen.add(el);
    const text = (el.innerText || el.textContent || '').trim();
    if (!texts.includes(text) || !visible(el)) continue;
    const rect = el.getBoundingClientRect();
    const context = [
      el.closest('.sd-Modal-portal-for-modal-3Zl2D')?.innerText || '',
      el.closest('.sd-Modal-container-tdA32')?.innerText || '',
      el.closest('.sd-Modal-drawer-IWRAv')?.innerText || '',
      el.closest('[class*="Modal"]')?.innerText || '',
      el.closest('[class*="drawer"]')?.innerText || '',
      el.closest('div')?.innerText || '',
      bodyText.slice(-2000)
    ].join(' ').slice(0, 2000);
    if (/cookie|cookies|隐私|privacy|使用条款|terms/i.test(context) || (pageHasCookieNotice && rect.top > window.innerHeight * 0.55)) {
      const clickable = el.closest('button,a,[role=button]') || el.querySelector('button,a,[role=button]') || el;
      clickable.click();
      return true;
    }
  }
  return false;
})()
"""

DJI_FILL_SELECT_FIELD_JS = """
async ({title, value, candidates}) => {
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const clean = text => String(text || '').replace(/\\s+/g, ' ').trim();
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const realClick = async el => {
    el.scrollIntoView({block: 'center', inline: 'center'});
    await sleep(250);
    el.focus?.();
    for (const type of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click']) {
      const EventCtor = type.startsWith('pointer') ? PointerEvent : MouseEvent;
      el.dispatchEvent(new EventCtor(type, {bubbles: true, cancelable: true, view: window, pointerType: 'mouse'}));
    }
    await sleep(300);
  };
  const fire = el => {
    el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: el.value || '' }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  };
  const setNativeValue = (el, text) => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const descriptor = Object.getOwnPropertyDescriptor(proto, 'value');
    el.focus();
    if (descriptor && descriptor.set) descriptor.set.call(el, text);
    else el.value = text;
    fire(el);
  };
  const fieldTitle = field => clean(
    field.querySelector('.title-IWWQ0Xa4L7')?.innerText
    || field.querySelector('.title-IWWQ0Xa4L7')?.textContent
    || ''
  ).replace(/\\*/g, '').trim();
  const fields = Array.from(document.querySelectorAll('.apply-field-Q2iJ7AtQGX')).filter(visible);
  const field = fields.find(el => fieldTitle(el) === title || fieldTitle(el).startsWith(title));
  if (!field) return false;
  const control = field.querySelector('.sd-Dropdown-container-282zZ, .sd-Input-container-3OoVt, input, textarea');
  if (!control) return false;
  await realClick(control);

  const wanted = [value, ...(candidates || [])].map(clean).filter(Boolean);
  const optionSelectors = '.sd-Dropdown-dropdown-1c-rG .sd-Select-common-item-3mSTZ, .sd-Dropdown-dropdown-1c-rG .sd-Menu-container-3HY1z, .sd-Dropdown-dropdown-1c-rG .option-label-p2B4XVc4Pn';
  const chooseVisible = async () => {
    const options = Array.from(document.querySelectorAll(optionSelectors)).filter(visible);
    for (const want of wanted) {
      const option = options.find(el => {
        const text = clean(el.innerText || el.textContent || '');
        return text === want || text.includes(want) || want.includes(text);
      });
      if (option) {
        const clickable = option.closest('.sd-Select-common-item-3mSTZ, .sd-Menu-container-3HY1z') || option;
        await realClick(clickable);
        await sleep(250);
        return true;
      }
    }
    return false;
  };
  if (await chooseVisible()) return true;

  const input = field.querySelector('input:not([type=hidden]), textarea');
  if (input && !input.disabled) {
    setNativeValue(input, value);
    await sleep(600);
    if (await chooseVisible()) return true;
    input.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, key: 'Enter' }));
    input.dispatchEvent(new KeyboardEvent('keyup', { bubbles: true, key: 'Enter' }));
    await sleep(250);
    const text = clean(field.innerText || field.textContent || '');
    return wanted.some(want => text.includes(want));
  }
  return false;
}
"""

DJI_FILL_TEXT_FIELD_JS = """
({title, value}) => {
  const clean = text => String(text || '').replace(/\\s+/g, ' ').trim();
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const fire = el => {
    el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: value }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    el.dispatchEvent(new Event('blur', { bubbles: true }));
  };
  const setNativeValue = el => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const descriptor = Object.getOwnPropertyDescriptor(proto, 'value');
    el.focus();
    if (descriptor && descriptor.set) descriptor.set.call(el, value);
    else el.value = value;
    fire(el);
  };
  const fieldTitle = field => clean(field.querySelector('.title-IWWQ0Xa4L7')?.innerText || '').replace(/\\*/g, '').trim();
  const field = Array.from(document.querySelectorAll('.apply-field-Q2iJ7AtQGX')).filter(visible)
    .find(el => fieldTitle(el) === title || fieldTitle(el).startsWith(title));
  if (!field) return false;
  const input = field.querySelector('input:not([type=hidden]), textarea');
  if (!input) return false;
  field.scrollIntoView({block: 'center', inline: 'center'});
  setNativeValue(input);
  return true;
}
"""

DJI_FILL_MONTH_RANGE_JS = """
async ({collection, index, part, year, month}) => {
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const clean = text => String(text || '').replace(/\\s+/g, ' ').trim();
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const realClick = async el => {
    el.scrollIntoView({block: 'center', inline: 'center'});
    await sleep(250);
    el.focus?.();
    for (const type of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click']) {
      const EventCtor = type.startsWith('pointer') ? PointerEvent : MouseEvent;
      el.dispatchEvent(new EventCtor(type, {bubbles: true, cancelable: true, view: window, pointerType: 'mouse'}));
    }
    await sleep(300);
  };
  const sectionName = collection === 'education' ? '教育背景'
    : collection === 'internships' ? '实习经历'
    : collection === 'projects' ? '项目经验'
    : collection === 'awards' ? '获奖经历'
    : '';
  if (!sectionName) return false;
  const blocks = Array.from(document.querySelectorAll('.apply-block-KRDTLLb5hU')).filter(visible);
  const block = blocks.find(el => clean(el.innerText || el.textContent || '').includes(sectionName));
  if (!block) return false;
  const groups = Array.from(block.querySelectorAll('.month-range-select')).filter(visible);
  const group = groups[index] || groups[0];
  if (!group) return false;

  const choose = async (slot, values) => {
    const currentGroup = (Array.from(block.querySelectorAll('.month-range-select')).filter(visible)[index] || group);
    const controls = Array.from(currentGroup.querySelectorAll('.sd-Dropdown-container-282zZ, .sd-Input-container-3OoVt')).filter(visible);
    const control = controls[slot];
    if (!control) return false;
    await realClick(control);
    const options = Array.from(document.querySelectorAll('.sd-Dropdown-dropdown-1c-rG .sd-Select-common-item-3mSTZ, .sd-Dropdown-dropdown-1c-rG .sd-Menu-container-3HY1z, .sd-Dropdown-dropdown-1c-rG .option-label-p2B4XVc4Pn')).filter(visible);
    for (const want of values.map(clean)) {
      const option = options.find(el => {
        const text = clean(el.innerText || el.textContent || '');
        return text === want || text === want.replace(/^0/, '') || text.includes(want);
      });
      if (option) {
        await realClick(option.closest('.sd-Select-common-item-3mSTZ, .sd-Menu-container-3HY1z') || option);
        await sleep(250);
        return true;
      }
    }
    return false;
  };
  const startSlot = part === 'start' ? 0 : 2;
  const monthSlot = part === 'start' ? 1 : 3;
  const monthText = String(Number(month));
  return await choose(startSlot, [String(year), `${year}年`])
    && await choose(monthSlot, [monthText, `${monthText}月`, String(month).padStart(2, '0')]);
}
"""


FIND_APPLY_BUTTONS_JS = """
(() => {
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const applyRe = /(申请职位|申请岗位|立即申请|立刻申请|马上申请|开始申请|去申请|我要申请|投递职位|立即投递|立刻投递|马上投递|投递|投简历|apply now|apply)/i;
  const finalRe = /(最终提交|确认投递|提交申请|提交|submit)/i;
  const safeRe = /^(申请职位|申请岗位|立即申请|立刻申请|马上申请|开始申请|去申请|我要申请|投递职位|投简历|apply now)$/i;
  const elements = Array.from(document.querySelectorAll('button,a,[role=button],div,span'));
  const candidates = [];
  const seen = new Set();
  document.querySelectorAll('[data-caa-apply-id]').forEach(el => el.removeAttribute('data-caa-apply-id'));
  let seq = 0;
  for (const el of elements) {
    if (!visible(el)) continue;
    const text = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
    if (!text || text.length > 80 || !applyRe.test(text) || finalRe.test(text)) continue;
    const clickable = el.closest('button,a,[role=button]') || el;
    if (!visible(clickable)) continue;
    if (seen.has(clickable)) continue;
    seen.add(clickable);
    const id = `apply-${Date.now()}-${seq++}`;
    clickable.setAttribute('data-caa-apply-id', id);
    const rect = clickable.getBoundingClientRect();
    candidates.push({
      id,
      text,
      x: rect.left + rect.width / 2,
      y: rect.top + rect.height / 2,
      area: rect.width * rect.height,
      tag: clickable.tagName.toLowerCase(),
      safe: safeRe.test(text)
    });
  }
  return candidates
    .sort((a, b) => {
      const aExact = /^(申请职位|申请岗位|立即申请|立刻申请|马上申请|投递职位|立即投递|立刻投递|马上投递|投递|投简历|apply now)$/i.test(a.text) ? 1 : 0;
      const bExact = /^(申请职位|申请岗位|立即申请|立刻申请|马上申请|投递职位|立即投递|立刻投递|马上投递|投递|投简历|apply now)$/i.test(b.text) ? 1 : 0;
      return bExact - aExact || a.area - b.area;
    })
    .slice(0, 10);
})()
"""


HAS_SECTION_JS = """
(label => {
  const clean = text => String(text || '').replace(/\\s+/g, ' ').trim();
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const wanted = clean(label);
  if (!wanted) return false;
  return Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,section,fieldset,legend,button,div,span'))
    .filter(visible)
    .some(el => {
      const text = clean(el.innerText || el.textContent || '');
      return text === wanted || text.includes(wanted);
    });
})
"""


COUNT_SECTION_ENTRIES_JS = """
(label => {
  const clean = text => String(text || '').replace(/\\s+/g, ' ').trim();
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const wanted = clean(label);
  // Feishu/Lark exposes one exact card per repeated record. Counting inputs
  // over-counts because both the field wrapper and its input carry a label.
  const feishuAliases = wanted.includes('教育')
    ? ['教育经历', '教育背景']
    : wanted.includes('实习')
      ? ['实习经历', '实习经验']
      : wanted.includes('工作')
        ? ['工作经历', '工作经验']
        : wanted.includes('项目')
          ? ['项目经历', '项目经验']
          : [wanted];
  const feishuModule = Array.from(document.querySelectorAll('.applyFormModuleWrapper__d8a302'))
    .find(wrapper => {
      const heading = clean(wrapper.querySelector('.applyFormModuleWrapper-left')?.innerText || '');
      return feishuAliases.includes(heading);
    });
  if (feishuModule) {
    return feishuModule.querySelectorAll('.apply-form-array-card__1d6856').length;
  }
  const sectionNames = [
    '个人信息','基本信息','教育经历','教育背景','校园经历','在校经历','社团经历','学生工作',
    '赛事经验','实习经历','实习经验','工作经历','工作经验','项目经验','项目经历',
    '获奖经历','奖项荣誉','荣誉奖励','语言能力','自我描述','论文/期刊','附件'
  ];
  const rawAnchors = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,section,fieldset,legend,button,div,span'))
    .filter(visible)
    .map(el => {
      const text = clean(el.innerText || el.textContent || '');
      const rect = el.getBoundingClientRect();
      const name = sectionNames.find(sectionName => text === sectionName || text.includes(sectionName)) || '';
      return {el, text, name, top: rect.top + window.scrollY, area: rect.width * rect.height};
    })
    .filter(item => item.name && item.text.length <= 80)
    .sort((a, b) => a.top - b.top);
  const anchors = [];
  for (const item of rawAnchors) {
    const duplicate = anchors.find(existing => existing.name === item.name && Math.abs(existing.top - item.top) < 24);
    if (!duplicate) {
      anchors.push(item);
    } else if ((item.text === item.name && duplicate.text !== duplicate.name) || item.area < duplicate.area) {
      Object.assign(duplicate, item);
    }
  }
  // Beisen/Phoenix pages also render a small fixed side-navigation anchor for
  // every section. Prefer the real section heading and ignore tiny nav nodes
  // when calculating the vertical range for repeated cards.
  const navigationLike = text => ['上传简历','投递意向','个人信息','简历附件']
    .filter(token => text.includes(token)).length >= 2;
  const sectionAnchors = anchors.filter(item => item.area >= 5000 && !navigationLike(item.text));
  const anchorPool = sectionAnchors.length ? sectionAnchors : anchors;
  const matching = anchorPool
    .filter(item => item.name === wanted || item.text === wanted || item.text.includes(wanted) || wanted.includes(item.name))
    .sort((a, b) => Number(b.text === wanted) - Number(a.text === wanted) || b.area - a.area);
  const current = matching[0];
  if (!current) return 0;
  const next = anchorPool.find(item => item.name !== current.name && item.top > current.top + 24);
  const start = current.top;
  const end = next ? next.top : Infinity;
  const controls = Array.from(document.querySelectorAll('input:not([type=hidden]), textarea, select'))
    .filter(visible)
    .filter(el => {
      const top = el.getBoundingClientRect().top + window.scrollY;
      return top >= start && top < end;
    });
  const contextFor = el => {
    const parts = [];
    ['aria-label', 'placeholder', 'data-form-field-i18n-name'].forEach(attr => parts.push(el.getAttribute(attr)));
    let node = el;
    for (let depth = 0; node && depth < 5; depth += 1, node = node.parentElement) {
      if (!node) break;
      const label = node.querySelector?.('label');
      if (label) parts.push(label.innerText || label.textContent || '');
      if (node.previousElementSibling) parts.push(node.previousElementSibling.innerText || node.previousElementSibling.textContent || '');
      parts.push(node.getAttribute?.('data-form-field-i18n-name'));
    }
    return clean(parts.filter(Boolean).join(' '));
  };
  const keyLabels = wanted.includes('教育')
    ? ['学校名称','学校','就读学校','学历','专业']
    : wanted.includes('实习')
      ? ['单位名称','公司名称','实习公司','实习单位','职位名称','岗位名称']
      : wanted.includes('工作')
        ? ['单位名称','公司名称','工作单位','职位名称','岗位名称']
        : wanted.includes('项目')
          ? ['项目名称']
          : ['名称'];
  const fieldLabelNodes = Array.from(document.querySelectorAll(
    '[data-form-field-i18n-name], .title-IWWQ0Xa4L7, [class*="form-item"] label, .ant-form-item-label label'
  ))
    .filter(visible)
    .filter(el => {
      const top = el.getBoundingClientRect().top + window.scrollY;
      return top >= start && top < end;
    });
  if (location.hostname === 'mokahr.com' || location.hostname.endsWith('.mokahr.com')) {
    let mokahrCount = 0;
    for (const key of keyLabels) {
      const matchingTitles = fieldLabelNodes.filter(el => {
        if (!el.matches('.title-IWWQ0Xa4L7, [class*="title-"]')) return false;
        const text = clean(el.innerText || el.textContent || '').replace(/\\*/g, '').trim();
        return text === key || text.startsWith(key);
      });
      mokahrCount = Math.max(mokahrCount, matchingTitles.length);
    }
    if (mokahrCount) return mokahrCount;
  }
  const phoenixCardContainers = new Set(
    fieldLabelNodes
      .filter(el => {
        const text = clean(el.getAttribute('data-form-field-i18n-name') || el.innerText || el.textContent || '');
        return keyLabels.some(key => text === key || text.includes(key));
      })
      .map(el => el.closest('.form.oneLineFormStyle'))
      .filter(Boolean)
  );
  if (phoenixCardContainers.size) return phoenixCardContainers.size;
  const hasPhoenixCards = fieldLabelNodes.some(el => el.closest('.form.oneLineFormStyle'));
  let maxCount = 0;
  for (const key of keyLabels) {
    const controlCount = controls.filter(el => contextFor(el).includes(key)).length;
    const containers = new Set(
      fieldLabelNodes
        .filter(el => {
          const text = clean(el.getAttribute('data-form-field-i18n-name') || el.innerText || el.textContent || '');
          return text === key || text.includes(key);
        })
        .map(el => el.closest('.form.oneLineFormStyle, [data-form-field-i18n-name], .apply-field-Q2iJ7AtQGX, .form-item, .ant-form-item, .el-form-item') || el)
    );
    const count = hasPhoenixCards ? containers.size : Math.max(controlCount, containers.size);
    if (count > maxCount) maxCount = count;
  }
  return maxCount || (controls.length ? 1 : 0);
})
"""


FIND_ADD_SECTION_JS = """
(label => {
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && rect.bottom > 8 && rect.top < window.innerHeight
      && rect.right > 0 && rect.left < window.innerWidth
      && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const rendered = el => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const safeToClick = el => {
    if (!visible(el)) return false;
    const rect = el.getBoundingClientRect();
    const x = rect.left + rect.width / 2;
    const y = rect.top + rect.height / 2;
    return x >= 0 && y >= 8 && x <= window.innerWidth && y <= window.innerHeight;
  };
  const clean = text => String(text || '').replace(/\\s+/g, ' ').trim();
  document.querySelectorAll('[data-caa-add-target]').forEach(el => el.removeAttribute('data-caa-add-target'));
  let markerSequence = 0;
  const mark = el => {
    const id = `add-${Date.now()}-${markerSequence++}`;
    el.setAttribute('data-caa-add-target', id);
    return {found: true, id, text: clean(el.innerText || el.textContent || '')};
  };
  const sectionLabel = String(label || '');
  const target = sectionLabel.replace(/经历$/, '');
  const re = new RegExp(`(添加|新增|增加|继续添加|\\\\+).*${target}|${target}.*(添加|新增|增加|继续添加|\\\\+)|^(添加|新增|增加|继续添加|\\\\+)$`);
  const bad = /(删除|移除|取消|保存|提交|下一步|上一步|显示|隐藏|菜单|历史记录|书签)/;
  // Resolve Feishu/Lark add buttons inside their exact named module before
  // falling back to broad text and geometry matching.
  const feishuAliases = sectionLabel.includes('教育')
    ? ['教育经历', '教育背景']
    : sectionLabel.includes('实习')
      ? ['实习经历', '实习经验']
      : sectionLabel.includes('工作')
        ? ['工作经历', '工作经验']
        : sectionLabel.includes('项目')
          ? ['项目经历', '项目经验']
          : [sectionLabel];
  const feishuModule = Array.from(document.querySelectorAll('.applyFormModuleWrapper__d8a302'))
    .find(wrapper => {
      const heading = clean(wrapper.querySelector('.applyFormModuleWrapper-left')?.innerText || '');
      return feishuAliases.includes(heading);
    });
  if (feishuModule) {
    const addButton = Array.from(feishuModule.querySelectorAll('button,[role=button]'))
      .find(el => clean(el.innerText || el.textContent || '') === '添加');
    if (addButton) {
      addButton.scrollIntoView({block: 'center', inline: 'center'});
      if (safeToClick(addButton)) return mark(addButton);
    }
  }
  const createFormSection = Array.from(document.querySelectorAll('.createFormSection-container'))
    .find(section => {
      const heading = clean(
        section.querySelector('.createFormSection-title, .createFormSection-left, .createFormSection-text')?.innerText || ''
      );
      return feishuAliases.includes(heading);
    });
  if (createFormSection) {
    const addButtons = Array.from(createFormSection.querySelectorAll(
      '.formOperate-addBtn, .addMore__d36c7e, .addMore-add, .formOperate-addBtn-container, button, a, [role=button], div, span'
    ))
      .filter(el => rendered(el) && clean(el.innerText || el.textContent || '') === '添加');
    const addButton = addButtons[addButtons.length - 1] || null;
    if (addButton) {
      const clickable = addButton.closest('.formOperate-addBtn, button, a, [role=button]') || addButton;
      clickable.scrollIntoView({block: 'center', inline: 'center'});
      if (safeToClick(clickable)) return mark(clickable);
    }
  }
  const sectionAnchor = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,section,fieldset,legend,button,div,span'))
    .filter(rendered)
    .find(el => {
      const text = clean(el.innerText || el.textContent || '');
      return text && text.length <= 80 && (text === sectionLabel || text.includes(sectionLabel) || text === target);
    });
  if (sectionAnchor) {
    sectionAnchor.scrollIntoView({block: 'center', inline: 'nearest'});
  }
  const allElements = Array.from(document.querySelectorAll('button,a,[role=button],div,span'));
  const globalCandidates = [];
  for (const el of allElements) {
    if (!visible(el)) continue;
    const text = clean(el.innerText || el.textContent || '');
    if (!text || text.length > 60 || bad.test(text)) continue;
    if (text.includes(`添加${sectionLabel}`) || text.includes(`新增${sectionLabel}`) || text.includes(`添加${target}`) || text.includes(`新增${target}`)) {
      const clickable = el.closest('button,a,[role=button]') || el;
      if (safeToClick(clickable)) {
        const rect = clickable.getBoundingClientRect();
        globalCandidates.push({ el: clickable, text, top: rect.top + window.scrollY, area: rect.width * rect.height });
      }
    }
  }
  if (globalCandidates.length) {
    const hit = globalCandidates.sort((a, b) => a.area - b.area || a.top - b.top)[0].el;
    hit.scrollIntoView({block: 'center', inline: 'center'});
    if (!safeToClick(hit)) return false;
    return mark(hit);
  }
  const sectionBlocks = Array.from(document.querySelectorAll('.apply-block-KRDTLLb5hU, [class*="apply-block"]'))
    .filter(visible)
    .filter(el => {
      const headers = Array.from(el.querySelectorAll('h1,h2,h3,h4,h5,div,span'))
        .filter(visible)
        .map(node => clean(node.innerText || node.textContent || ''))
        .filter(text => text && text.length <= 30);
      return headers.some(text => text === sectionLabel || text.includes(sectionLabel) || text === target);
    })
    .map(el => ({ el, rect: el.getBoundingClientRect() }))
    .sort((a, b) => (a.rect.height * a.rect.width) - (b.rect.height * b.rect.width))
    .map(item => item.el);
  const addText = /^(\\+\\s*)?(添加|新增|增加)$|^\\+\\s*添加$/;
  for (const block of sectionBlocks) {
    const blockButtons = Array.from(block.querySelectorAll('button,a,[role=button],div,span'))
      .filter(visible)
      .map(el => {
        const clickable = el.closest('button,a,[role=button]') || el;
        const rect = clickable.getBoundingClientRect();
        return {
          el: clickable,
          text: clean(el.innerText || el.textContent || ''),
          top: rect.top + window.scrollY,
          right: rect.right,
          area: rect.width * rect.height,
        };
      })
      .filter(item => item.text && item.text.length <= 20 && !bad.test(item.text) && addText.test(item.text) && safeToClick(item.el));
    if (blockButtons.length) {
      const hit = blockButtons.sort((a, b) => a.top - b.top || b.right - a.right || a.area - b.area)[0].el;
      hit.scrollIntoView({block: 'center', inline: 'center'});
      if (!safeToClick(hit)) return false;
      return mark(hit);
    }
  }
  const sectionNames = ['个人信息','教育经历','教育背景','赛事经验','实习经历','工作经历','项目经验','项目经历','获奖经历','语言能力','自我描述','论文/期刊','附件'];
  const anchors = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,section,fieldset,legend,button,div,span'))
    .filter(visible)
    .map(el => ({ el, text: clean(el.innerText || el.textContent || ''), top: el.getBoundingClientRect().top + window.scrollY }))
    .filter(item => item.text && item.text.length <= 80 && sectionNames.some(name => item.text === name || item.text.includes(name)))
    .sort((a, b) => a.top - b.top);
  const current = anchors.find(item => item.text.includes(sectionLabel) || item.text.includes(target));
  const start = current ? current.top : -Infinity;
  const next = current ? anchors.find(item => item.top > current.top + 5) : null;
  const end = next ? next.top : Infinity;
  const elements = allElements;
  const candidates = [];
  for (const el of elements) {
    if (!visible(el)) continue;
    const rectTop = el.getBoundingClientRect().top + window.scrollY;
    if (rectTop < start || rectTop >= end) continue;
    const text = clean(el.innerText || el.textContent || '');
    if (!text || text.length > 60 || bad.test(text) || !re.test(text)) continue;
    const clickable = el.closest('button,a,[role=button]') || el;
    if (!safeToClick(clickable)) continue;
    candidates.push({ el: clickable, text, top: rectTop });
  }
  if (!candidates.length && current) {
    const buttonTexts = /^(\\+\\s*)?(添加|新增|增加)$|^\\+\\s*添加$/;
    for (const el of elements) {
      if (!visible(el)) continue;
      const rect = el.getBoundingClientRect();
      const rectTop = rect.top + window.scrollY;
      if (rectTop < start - 24 || rectTop >= end) continue;
      const text = clean(el.innerText || el.textContent || '');
      if (!buttonTexts.test(text) || bad.test(text)) continue;
      const clickable = el.closest('button,a,[role=button]') || el;
      if (!safeToClick(clickable)) continue;
      candidates.push({ el: clickable, text, top: rectTop, right: rect.right });
    }
  }
  if (!candidates.length) return false;
  const hit = candidates.sort((a, b) => a.top - b.top || (b.right || 0) - (a.right || 0))[0].el;
  hit.scrollIntoView({block: 'center', inline: 'center'});
  if (!safeToClick(hit)) return false;
  return mark(hit);
})
"""


SCAN_FIELDS_JS = """
(() => {
  document.querySelectorAll('[data-caa-id]').forEach(
    el => el.removeAttribute('data-caa-id')
  );
  const clean = text => String(text || '')
    .replace(/new[_\\s-]?password/ig, ' ')
    .replace(/\\bnope\\b/ig, ' ')
    .replace(/\\+86/g, ' ')
    .replace(/请选择/g, '请选择 ')
    .replace(/\\s+/g, ' ')
    .replace(/[：:]/g, '')
    .trim();
  const normalize = text => clean(text);
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const ownText = node => Array.from(node.childNodes || [])
    .filter(child => child.nodeType === Node.TEXT_NODE)
    .map(child => child.textContent)
    .join(' ');
  const sectionRules = [
    ['personal', ['个人信息', '基本信息']],
    ['education', ['教育经历', '教育背景']],
    ['campus', ['校园经历', '在校经历', '社团经历', '学生工作']],
    ['competition', ['赛事经验']],
    ['internships', ['实习经历', '实习经验']],
    ['work', ['工作经历', '工作经验']],
    ['projects', ['项目经验', '项目经历']],
    ['awards', ['获奖经历', '奖项荣誉', '荣誉奖励']],
    ['languages', ['语言能力', '语言证书']],
    ['self_description', ['自我描述', '补充说明']],
    ['publications', ['论文/期刊', '论文期刊']],
    ['attachments', ['附件', '附件链接', '作品附件']]
  ];
  const sectionAnchors = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,section,fieldset,legend,button,div,span'))
    .filter(visible)
    .map(el => {
      const text = clean(el.innerText || el.textContent || '');
      if (!text || text.length > 80) return null;
      const rule = sectionRules.find(([, labels]) => labels.some(label => text === label || text.includes(label)));
      if (!rule) return null;
      return { name: rule[0], text, top: el.getBoundingClientRect().top + window.scrollY };
    })
    .filter(Boolean)
    .sort((a, b) => a.top - b.top);
  const sectionFor = el => {
    const top = el.getBoundingClientRect().top + window.scrollY;
    let found = '';
    for (const anchor of sectionAnchors) {
      if (anchor.top <= top + 8) found = anchor.name;
      else break;
    }
    return found;
  };
  const meaningful = text => {
    const value = clean(text);
    if (!value) return '';
    if (/^(new[_\\s-]?password|nope|on|off|true|false)$/i.test(value)) return '';
    return value;
  };
  const isPhonePrefixInput = el => {
    const placeholder = el.getAttribute('placeholder') || '';
    const aria = el.getAttribute('aria-label') || '';
    const title = el.getAttribute('title') || '';
    const raw = [
      el.value,
      placeholder,
      aria,
      title,
      el.parentElement?.innerText || '',
      el.parentElement?.parentElement?.innerText || ''
    ].filter(Boolean).join(' ').trim();
    if (/手机|手机号|手机号码|请输入手机号|mobile|phone/i.test(`${placeholder} ${aria}`)) return false;
    if (/^\\+\\d{1,4}$/.test(raw)) return true;
    const rect = el.getBoundingClientRect();
    if (/\\+86|区号|country code/i.test(raw) && !/请输入手机号|手机号码|手机号/.test(raw)) return true;
    return rect.width > 0 && rect.width < 120 && /\\+86|区号|country code/i.test(raw);
  };
  const contextFor = el => {
    const parts = [];
    const id = el.id;
    if (id) {
      const label = document.querySelector(`label[for="${CSS.escape(id)}"]`);
      if (label) parts.push(label.textContent);
    }
    const dataLabel = el.getAttribute('data-form-field-i18n-name');
    if (dataLabel) parts.push(dataLabel);
    ['aria-label', 'placeholder'].forEach(attr => parts.push(meaningful(el.getAttribute(attr))));
    let node = el;
    for (let depth = 0; node && depth < 6; depth += 1) {
      const parent = node.parentElement;
      if (!parent) break;
      const parentDataLabel = parent.getAttribute('data-form-field-i18n-name');
      if (parentDataLabel) parts.push(parentDataLabel);
      if (node.previousElementSibling) parts.push(node.previousElementSibling.innerText || node.previousElementSibling.textContent || '');
      if (parent.previousElementSibling) parts.push(parent.previousElementSibling.innerText || parent.previousElementSibling.textContent || '');
      const label = parent.querySelector('label');
      if (label) parts.push(label.textContent);
      parts.push(ownText(parent));
      node = parent;
    }
    return normalize(parts.filter(Boolean).join(' '));
  };
  const labelFor = el => {
    const dataLabel = el.getAttribute('data-form-field-i18n-name');
    if (meaningful(dataLabel)) return meaningful(dataLabel).slice(0, 120);
    let node = el.parentElement;
    for (let depth = 0; node && depth < 10; depth += 1, node = node.parentElement) {
      const parentDataLabel = node.getAttribute('data-form-field-i18n-name');
      if (meaningful(parentDataLabel)) return meaningful(parentDataLabel).slice(0, 120);
    }
    const optionText = el.closest('.ud__radio__wrapper, .ud__checkbox__wrapper, .atsx-checkbox-wrapper')?.innerText;
    if (meaningful(optionText)) return meaningful(optionText).slice(0, 120);
    const formItem = el.closest('.form-item, .ant-form-item, .el-form-item');
    if (formItem) {
      const labelNode = formItem.querySelector('label.form-item__text, .form-item__text, label, .ant-form-item-label label, .el-form-item__label');
      const label = meaningful(labelNode?.innerText || labelNode?.textContent || '');
      if (label && !/^(请选择|请输入)$/i.test(label)) return label.slice(0, 120);
    }
    const checkboxText = el.closest('.phoenix-checkbox')?.querySelector('.phoenix-checkbox__text')?.innerText;
    if (meaningful(checkboxText)) return meaningful(checkboxText).slice(0, 120);
    const direct = [
      el.getAttribute('aria-label'),
      el.getAttribute('placeholder'),
      el.closest('label')?.innerText,
      el.parentElement?.querySelector('label')?.innerText
    ].map(meaningful).find(Boolean);
    if (direct && !/^(请选择|请选择\\s*)$/i.test(direct)) return direct.slice(0, 120);
    const ctx = contextFor(el);
    const compact = ctx
      .replace(/(请选择\\s*){2,}/g, '请选择 ')
      .replace(/(年\\s*){2,}/g, '年 ')
      .replace(/(月\\s*){2,}/g, '月 ')
      .trim();
    return (compact.split(/\\s{2,}|\\n/)[0] || compact).slice(0, 120);
  };
  const requiredFor = el => {
    if (el.required || el.getAttribute('aria-required') === 'true') return true;
    const ctx = contextFor(el);
    return /必填|required|\\*/i.test(ctx);
  };
  const fields = [];
  let seq = 0;
  for (const el of Array.from(document.querySelectorAll('input, textarea, select'))) {
    if (!visible(el)) continue;
    const tag = el.tagName.toLowerCase();
    const inputType = (el.getAttribute('type') || tag).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset'].includes(inputType)) continue;
    if (/搜索职位关键词|搜索.*职位|search/i.test(el.getAttribute('placeholder') || '')) continue;
    if (el.closest('header, nav, [class*="Header"], [class*="header"], [class*="nav"]')) continue;
    if (isPhonePrefixInput(el)) continue;
    const id = `caa-${Date.now()}-${seq++}`;
    el.setAttribute('data-caa-id', id);
    const customWidget = !!el.closest(
      '.phoenix-select,.ud__select,.atsx-select,.ant-select,.el-select,' +
      '.sd-Dropdown-container-282zZ,[class*="Dropdown"],[class*="date-picker"],[class*="picker"]'
    );
    const manual = inputType === 'file' || inputType === 'checkbox' || inputType === 'radio' || el.disabled || customWidget;
    fields.push({
      id,
      tag,
      type: inputType,
      label: labelFor(el),
      context: contextFor(el),
      section: sectionFor(el),
      required: requiredFor(el),
      value: el.value || '',
      options: tag === 'select' ? Array.from(el.options).map(option => option.textContent.trim()).filter(Boolean) : [],
      readOnly: !!el.readOnly,
      manual,
      manualReason: inputType === 'file'
        ? '文件上传控件'
        : (customWidget ? '自定义下拉/日期/级联控件，建议人工确认' : (manual ? '单选/多选或不可编辑控件' : ''))
    });
  }
  // Feishu/Lark repeated records have real card containers. Bind every field
  // to that container instead of inferring record identity from the Nth label
  // on the whole page; a hidden or conditional field must not shift all later
  // education/internship/project mappings.
  const feishuMarker = location.hostname === 'jobs.feishu.cn'
    || location.hostname.endsWith('.jobs.feishu.cn');
  if (feishuMarker) {
    const feishuModules = [
      ['personal', ['基本信息', '个人信息']],
      ['education', ['教育经历', '教育背景']],
      ['internships', ['实习经历', '实习经验']],
      ['work', ['工作经历', '工作经验']],
      ['projects', ['项目经历', '项目经验']],
      ['awards', ['获奖经历', '奖项荣誉', '荣誉奖励']],
      ['languages', ['语言能力', '语言证书']],
      ['self_evaluation', ['自我评价', '自我介绍']],
      ['portfolio', ['作品', '作品集']]
    ];
    const wrappers = Array.from(document.querySelectorAll(
      '.applyFormModuleWrapper__d8a302,.createFormSection-container,[class*="applyFormModuleWrapper"]'
    ));
    for (const wrapper of wrappers) {
      const heading = clean(
        wrapper.querySelector(
          '.applyFormModuleWrapper-left,.createFormSection-title,.createFormSection-left,[class*="ModuleWrapper-left"]'
        )?.innerText || ''
      );
      const module = feishuModules.find(([, titles]) => titles.includes(heading));
      if (!module) continue;
      const cards = Array.from(wrapper.querySelectorAll(
        '.apply-form-array-card__1d6856,[class*="apply-form-array-card"]'
      )).filter((card, index, all) => !all.some(
        (other, otherIndex) => otherIndex !== index && card.contains(other)
      ));
      for (const field of fields) {
        const el = document.querySelector(`[data-caa-id="${CSS.escape(field.id || '')}"]`);
        if (!el || !wrapper.contains(el)) continue;
        field.section = module[0];
        const card = el.closest(
          '.apply-form-array-card__1d6856,[class*="apply-form-array-card"]'
        );
        const cardIndex = card ? cards.indexOf(card) : -1;
        if (cardIndex >= 0) field.cardIndex = cardIndex;
      }
    }
  }
  // zhiye/Phoenix uses `.form-part` for individual field rows.  The actual
  // repeated-record container is `.form.oneLineFormStyle`.  Treating field
  // rows as cards shifts every second record back to index 0 and permits
  // cross-attribute fallbacks, so resolve exact module roots first and bind
  // every field to its owning record container.
  const zhiyeModules = [
    ['personal', ['个人信息', '基本信息']],
    ['education', ['教育经历', '教育背景']],
    ['campus', ['在校职务', '校园经历', '在校经历']],
    ['internships', ['实习经历', '实习经验']],
    ['work', ['工作经历', '工作经验']],
    ['projects', ['项目经历', '项目经验']],
    ['awards', ['获奖情况', '获奖经历', '奖项荣誉', '荣誉奖励', '获奖']],
    ['languages', ['语言能力', '语言证书']],
    ['certificates', ['职业资格证书', '资格证书', '证书']],
    ['publications', ['论文/期刊', '论文期刊', '论文']],
    ['family', ['家庭情况', '家庭成员']],
    ['self_evaluation', ['自我评价', '自我介绍']],
    ['portfolio', ['作品', '作品集']],
    ['attachments', ['附件', '简历附件']]
  ];
  const zhiyeMarker = (location.hostname === 'zhiye.com' || location.hostname.endsWith('.zhiye.com'))
    && document.querySelector('.form.oneLineFormStyle');
  if (zhiyeMarker) {
    const exactText = (el, title) => {
      const text = clean(el?.innerText || el?.textContent || '');
      const direct = clean(Array.from(el?.childNodes || [])
        .filter(node => node.nodeType === Node.TEXT_NODE)
        .map(node => node.textContent || '')
        .join(' '));
      return text === title || direct === title;
    };
    const recordCards = root => Array.from(root?.querySelectorAll('.form.oneLineFormStyle') || [])
      .filter(visible)
      .filter((card, index, cards) => !cards.some(
        (other, otherIndex) => otherIndex !== index && other.contains(card)
      ));
    const sectionRoot = titles => {
      const candidates = [];
      const headings = Array.from(document.querySelectorAll(
        'h1,h2,h3,h4,h5,h6,legend,label,div,span'
      )).filter(visible).filter(el => titles.some(title => exactText(el, title)));
      for (const heading of headings) {
        let node = heading;
        for (let depth = 0; node && depth < 14; depth += 1, node = node.parentElement) {
          if (!node || node === document.body || node === document.documentElement) break;
          const cards = recordCards(node).length;
          const controls = node.querySelectorAll(
            'input:not([type=hidden]),textarea,select,.phoenix-select'
          ).length;
          if (!cards && !controls) continue;
          const rect = node.getBoundingClientRect();
          candidates.push({
            root: node,
            cards,
            controls,
            area: Math.max(1, rect.width * rect.height),
            depth
          });
          break;
        }
      }
      candidates.sort((a, b) =>
        Number(!a.cards) - Number(!b.cards)
        || a.controls - b.controls
        || a.area - b.area
        || a.depth - b.depth
      );
      return candidates[0]?.root || null;
    };
    const resolvedModules = zhiyeModules.map(([name, titles]) => {
      const root = sectionRoot(titles);
      return root ? {name, root, cards: recordCards(root)} : null;
    }).filter(Boolean);
    for (const field of fields) {
      const el = document.querySelector(`[data-caa-id="${CSS.escape(field.id || '')}"]`);
      if (!el) continue;
      const modules = resolvedModules.filter(module => module.root.contains(el));
      modules.sort((a, b) => a.root.querySelectorAll('input,textarea,select').length
        - b.root.querySelectorAll('input,textarea,select').length);
      const module = modules[0];
      if (!module) continue;
      field.section = module.name;
      const card = el.closest('.form.oneLineFormStyle');
      const cardIndex = card ? module.cards.indexOf(card) : -1;
      if (cardIndex >= 0) field.cardIndex = cardIndex;
    }
    const personalModule = resolvedModules.find(module => module.name === 'personal');
    const personalRoot = personalModule?.root || null;
    const personalCard = personalModule?.cards?.[0] || personalRoot;
    const addChoiceField = (label, title, options) => {
      if (!personalCard || fields.some(field => field.section === 'personal' && field.label === label)) return;
      fields.push({
        id: `caa-zhiye-${label}`,
        ids: null,
        tag: 'div',
        type: 'radio',
        label,
        context: `${label} ${options.join(' ')}`,
        section: 'personal',
        cardIndex: 0,
        required: false,
        options,
        value: '',
        readOnly: false,
        manual: true,
        manualReason: 'zhiye 自定义单选控件',
        zhiyeControl: 'choice',
        zhiyeTitle: title
      });
    };
    const personalText = clean(personalCard?.innerText || '');
    if (personalText.includes('性别') && personalText.includes('男') && personalText.includes('女')) {
      addChoiceField('性别', '性别', ['男', '女']);
    }
    if (personalText.includes('婚否')) {
      addChoiceField('婚否', '婚否', ['未婚', '已婚', '离异', '保密', '丧偶']);
    }
  }
  // Mokahr inputs often expose the selected value as their placeholder/label,
  // while the stable semantic title lives on the owning apply-field wrapper.
  // Promote that title before planning so a current value such as “会计学” or
  // “硕士” can never be mistaken for the next field's meaning.
  const mokahrMarker = location.hostname === 'mokahr.com' || location.hostname.endsWith('.mokahr.com');
  if (mokahrMarker) {
    const ownerSelector = '.apply-field-Q2iJ7AtQGX, .item-CNFmjn2r6y, .item-half-mz_My7kExy, .form-item, .ant-form-item';
    const titleSelectors = [
      '.title-IWWQ0Xa4L7',
      '[class*="title-"]',
      'label.form-item__text',
      '.form-item__text',
      '.ant-form-item-label label',
      '.el-form-item__label'
    ];
    const titleFor = (owner, field) => {
      for (const selector of titleSelectors) {
        const node = owner?.querySelector(selector);
        const title = clean(node?.innerText || node?.textContent || '').replace(/^\\*+|\\*+$/g, '').trim();
        if (!title || title.length > 80) continue;
        if (/^(请选择|请输入|必填项未填写|未填写)$/.test(title)) continue;
        if (field.value && clean(field.value) === title) continue;
        return title;
      }
      return '';
    };
    fields.sort((a, b) => {
      const aEl = document.querySelector(`[data-caa-id="${CSS.escape(a.id || '')}"]`);
      const bEl = document.querySelector(`[data-caa-id="${CSS.escape(b.id || '')}"]`);
      if (!aEl || !bEl || aEl === bEl) return 0;
      return aEl.compareDocumentPosition(bEl) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
    });
    const occurrenceCounts = {};
    for (const field of fields) {
      const el = document.querySelector(`[data-caa-id="${CSS.escape(field.id || '')}"]`);
      const owner = el?.closest(ownerSelector);
      if (!owner) continue;
      const title = titleFor(owner, field);
      if (!title) continue;
      field.label = title;
      field.mokahrTitle = title;
      field.context = clean(`${title} ${field.context || ''}`);
      if (['education', 'internships', 'work', 'projects', 'awards', 'family'].includes(field.section)) {
        const key = `${field.section}|${title}|${field.type}`;
        field.cardIndex = occurrenceCounts[key] || 0;
        occurrenceCounts[key] = field.cardIndex + 1;
      }
    }
  }
  // Hotjob's fixed left navigation duplicates section titles and makes a
  // page-wide vertical-anchor scan assign fields to the wrong modules. Resolve
  // the smallest real section container that owns both its content heading and
  // the field, then synthesize Ant Design select/date controls that do not
  // expose a normally visible input.
  const hotjobMarker = location.hostname === 'wecruit.hotjob.cn'
    && /resumeOperation\\.html/i.test(location.pathname);
  if (hotjobMarker) {
    const hotjobModules = [
      ['personal', ['个人基本信息', '基本信息']],
      ['education', ['教育经历']],
      ['preferences', ['求职意向']],
      ['honors', ['实践荣誉']],
      ['publications', ['科研成果']],
      ['internships', ['实习经历']],
      ['projects', ['项目经验', '项目经历']],
      ['campus', ['其他实践活动']],
      ['languages', ['外语能力']],
      ['skills', ['计算机技能']],
      ['hobbies', ['个人爱好']],
      ['family', ['家庭关系']],
      ['self_evaluation', ['自我评价']]
    ];
    const exactText = (el, title) => {
      const text = clean(el?.innerText || el?.textContent || '');
      const direct = clean(Array.from(el?.childNodes || [])
        .filter(node => node.nodeType === Node.TEXT_NODE)
        .map(node => node.textContent || '')
        .join(' '));
      return text === title || direct === title;
    };
    const rootForTitles = titles => {
      const headings = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6,legend,label,div,span'))
        .filter(visible)
        .filter(el => titles.some(title => exactText(el, title)));
      const roots = [];
      for (const heading of headings) {
        let node = heading;
        for (let depth = 0; node && depth < 12; depth += 1, node = node.parentElement) {
          if (!node || node === document.body) break;
          const count = node.querySelectorAll(
            '.ant-form-item,input:not([type=hidden]),textarea,select,.ant-select,.ant-calendar-picker,.ant-picker'
          ).length;
          if (!count) continue;
          const rect = node.getBoundingClientRect();
          roots.push({root: node, count, area: Math.max(1, rect.width * rect.height)});
          break;
        }
      }
      roots.sort((a, b) => a.count - b.count || a.area - b.area);
      return roots[0]?.root || null;
    };
    const moduleRoots = hotjobModules
      .map(([name, titles]) => ({name, root: rootForTitles(titles)}))
      .filter(item => item.root);
    const moduleFor = el => moduleRoots
      .filter(item => item.root.contains(el))
      .sort((a, b) => {
        const aRect = a.root.getBoundingClientRect();
        const bRect = b.root.getBoundingClientRect();
        return (aRect.width * aRect.height) - (bRect.width * bRect.height);
      })[0]?.name || '';
    for (const formItem of Array.from(document.querySelectorAll('.ant-form-item')).filter(visible)) {
      if (formItem.querySelector('[data-caa-id]')) continue;
      const control = formItem.querySelector(
        '.ant-select,.ant-cascader-picker,.ant-calendar-picker,.ant-picker'
      );
      if (!control || !visible(control)) continue;
      const id = `caa-${Date.now()}-${seq++}`;
      control.setAttribute('data-caa-id', id);
      const isDate = control.matches('.ant-calendar-picker,.ant-picker')
        || !!control.querySelector('.ant-calendar-picker-input,.ant-picker-input');
      fields.push({
        id,
        tag: control.tagName.toLowerCase(),
        type: isDate ? 'date' : 'select',
        label: labelFor(control),
        context: contextFor(control),
        section: moduleFor(control),
        required: requiredFor(control),
        value: control.querySelector('input:not([type=hidden])')?.value || '',
        options: [],
        readOnly: false,
        manual: true,
        manualReason: isDate ? 'Hotjob Ant Design 日期控件' : 'Hotjob Ant Design 下拉/级联控件',
        hotjobControl: isDate ? 'date' : 'select'
      });
    }
    fields.sort((a, b) => {
      const aEl = document.querySelector(`[data-caa-id="${CSS.escape(a.id || '')}"]`);
      const bEl = document.querySelector(`[data-caa-id="${CSS.escape(b.id || '')}"]`);
      if (!aEl || !bEl || aEl === bEl) return 0;
      return aEl.compareDocumentPosition(bEl) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
    });
    const occurrenceCounts = {};
    for (const field of fields) {
      const el = document.querySelector(`[data-caa-id="${CSS.escape(field.id || '')}"]`);
      if (!el) continue;
      const module = moduleFor(el);
      if (!module) continue;
      field.section = module;
      const wrapper = el.closest('.ant-select,.ant-cascader-picker,.ant-calendar-picker,.ant-picker');
      if (wrapper) {
        field.hotjobControl = wrapper.matches('.ant-calendar-picker,.ant-picker')
          || !!wrapper.querySelector('.ant-calendar-picker-input,.ant-picker-input')
          ? 'date'
          : 'select';
        field.manual = true;
      } else if (['radio', 'checkbox'].includes(field.type)) {
        field.hotjobControl = field.type;
      }
      if (
        ['education', 'internships', 'projects', 'family'].includes(module)
        && !['radio', 'checkbox'].includes(field.type)
      ) {
        const occurrenceKey = `${module}|${clean(field.label || '')}|${field.type}`;
        field.cardIndex = occurrenceCounts[occurrenceKey] || 0;
        occurrenceCounts[occurrenceKey] = field.cardIndex + 1;
      }
    }
  }
  return fields;
})()
"""


UPLOAD_MARK_JS = """
(() => {
  const normalize = text => String(text || '').replace(/\\s+/g, ' ').trim().toLowerCase();
  const contextFor = el => {
    const parts = [];
    ['aria-label', 'placeholder', 'name', 'id', 'accept'].forEach(attr => parts.push(el.getAttribute(attr)));
    let node = el;
    for (let depth = 0; node && depth < 5; depth += 1) {
      node = node.parentElement;
      if (node) parts.push(node.innerText || node.textContent || '');
    }
    return normalize(parts.filter(Boolean).join(' '));
  };
  const candidates = Array.from(document.querySelectorAll('input[type=file]')).map((el, index) => {
    const context = contextFor(el);
    let score = 0;
    if (/简历|resume|cv/.test(context)) score += 20;
    if (/上传|附件|文件|file/.test(context)) score += 4;
    if (/照片|头像|photo|avatar|作品|portfolio|论文|paper/.test(context)) score -= 25;
    return { index, context: context.slice(0, 240), score };
  }).sort((a, b) => b.score - a.score);
  const chosen = candidates.find(item => item.score > 0) || (candidates.length === 1 ? candidates[0] : null);
  document.querySelectorAll('[data-caa-upload-target]').forEach(el => el.removeAttribute('data-caa-upload-target'));
  if (!chosen) return { found: false, candidates };
  document.querySelectorAll('input[type=file]')[chosen.index].setAttribute('data-caa-upload-target', 'resume');
  return { found: true, chosen, candidates };
})()
"""


CLICK_UPLOAD_TRIGGER_JS = """
(() => {
  const visible = el => !!(el && (el.offsetWidth || el.offsetHeight || el.getClientRects().length));
  const bad = /照片|头像|photo|avatar|作品|portfolio|论文|paper/i;
  const good = /上传简历|简历上传|选择简历|上传.*resume|resume|cv/i;
  for (const el of Array.from(document.querySelectorAll('button,a,[role=button],div,span,label'))) {
    if (!visible(el)) continue;
    const text = (el.innerText || el.textContent || '').trim();
    const context = ((el.closest('div') || el).innerText || text).slice(0, 300);
    if (bad.test(context)) continue;
    if (good.test(text) || good.test(context)) {
      (el.closest('button,a,[role=button],label') || el).click();
      return true;
    }
  }
  return false;
})()
"""


CLEAR_FORM_JS = """
(() => {
  const visible = el => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const fire = el => {
    ['input', 'change', 'blur'].forEach(name => el.dispatchEvent(new Event(name, { bubbles: true })));
  };
  const setNativeValue = (el, value) => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const descriptor = Object.getOwnPropertyDescriptor(proto, 'value');
    if (descriptor && descriptor.set) descriptor.set.call(el, value);
    else el.value = value;
    fire(el);
  };
  const result = { text: 0, select: 0, check: 0, editable: 0, skippedFiles: 0, failed: [] };
  for (const el of Array.from(document.querySelectorAll('input, textarea, select'))) {
    if (!visible(el) || el.disabled) continue;
    const tag = el.tagName;
    const type = (el.getAttribute('type') || tag).toLowerCase();
    if (type === 'file') {
      result.skippedFiles += 1;
      continue;
    }
    if (['hidden', 'submit', 'button', 'image', 'reset'].includes(type)) continue;
    try {
      if (tag === 'SELECT') {
        const empty = Array.from(el.options).find(option => !option.value || /请选择|请选择|select/i.test(option.textContent || ''));
        el.value = empty ? empty.value : (el.options[0]?.value || '');
        fire(el);
        result.select += 1;
      } else if (type === 'checkbox' || type === 'radio') {
        if (el.checked) {
          el.checked = false;
          fire(el);
          result.check += 1;
        }
      } else {
        if (el.value) {
          setNativeValue(el, '');
          result.text += 1;
        }
      }
      el.style.outline = '';
      el.style.outlineOffset = '';
    } catch (error) {
      result.failed.push({ type, reason: String(error) });
    }
  }
  for (const el of Array.from(document.querySelectorAll('[contenteditable="true"]'))) {
    if (!visible(el)) continue;
    try {
      if ((el.innerText || '').trim()) {
        el.innerText = '';
        fire(el);
        result.editable += 1;
      }
    } catch (error) {
      result.failed.push({ type: 'contenteditable', reason: String(error) });
    }
  }
  return result;
})()
"""


CLEAR_SELECTED_FIELDS_JS = """
ids => {
  const fire = el => {
    ['input', 'change', 'blur'].forEach(name => el.dispatchEvent(new Event(name, {bubbles: true})));
  };
  const setNativeValue = (el, value) => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const descriptor = Object.getOwnPropertyDescriptor(proto, 'value');
    if (descriptor?.set) descriptor.set.call(el, value);
    else el.value = value;
    fire(el);
  };
  const result = {cleared: 0, failed: []};
  for (const id of (ids || [])) {
    const el = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
    if (!el) {
      result.failed.push({id, reason: '控件已消失'});
      continue;
    }
    try {
      if (el.isContentEditable) {
        el.innerText = '';
        fire(el);
      } else {
        setNativeValue(el, '');
      }
      result.cleared += 1;
    } catch (error) {
      result.failed.push({id, reason: String(error)});
    }
  }
  return result;
}
"""


VERIFY_INTERNSHIP_DESCRIPTION_JS = """
({id, expected, identity}) => {
  const exact = value => String(value || '').replace(/\\r\\n?/g, '\\n').trim();
  const compact = value => exact(value).replace(/\\s+/g, '').toLowerCase();
  const visible = el => {
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0
      && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const controlMeta = el => {
    const form = el.closest('.form-item, .form-item-container, .ant-form-item, .el-form-item, [class*="formItem"], [class*="form-item"]');
    return [
      el.getAttribute('aria-label') || '',
      el.getAttribute('placeholder') || '',
      form?.innerText || '',
      el.parentElement?.innerText || ''
    ].join(' ');
  };
  const controlValue = el => el.value || el.innerText || el.textContent || '';
  const cardSelectors = [
    '.apply-form-array-card__1d6856',
    '[class*="array-card"]',
    '[class*="experience-card"]',
    '[class*="experienceCard"]',
    '.form-part',
    '[data-card-index]'
  ];
  const field = document.querySelector(`[data-caa-id="${CSS.escape(id || '')}"]`);
  if (!field) return {ok: false, reason: '实习描述控件在写入后消失', actual: ''};
  const actual = exact(field.value || field.innerText || field.textContent || '');
  const wanted = exact(expected);
  if (actual !== wanted) {
    return {
      ok: false,
      reason: '实习描述写入后与 YAML 不一致',
      actual,
      expected: wanted
    };
  }

  const expectedCompany = exact(identity?.company || '');
  const expectedTitle = exact(identity?.title || '');
  let card = field.closest(cardSelectors.join(','));
  if (!card) {
    let node = field.parentElement;
    for (let depth = 0; node && depth < 12; depth += 1, node = node.parentElement) {
      const controls = Array.from(node.querySelectorAll('input:not([type=hidden]), textarea, select'))
        .filter(visible);
      const text = node.innerText || node.textContent || '';
      if (controls.length >= 3 && /(公司|单位|实习|职位|岗位|职务)/.test(text)) {
        card = node;
        break;
      }
    }
  }
  if (card && (expectedCompany || expectedTitle)) {
    const controls = Array.from(card.querySelectorAll('input:not([type=hidden]), textarea, select'))
      .filter(visible);
    const companyControl = controls.find(control => /(公司|单位|实习公司|工作单位)/.test(controlMeta(control)));
    const titleControl = controls.find(control => /(职位|岗位|职务)/.test(controlMeta(control)));
    if (expectedCompany && companyControl && !compact(controlValue(companyControl)).includes(compact(expectedCompany))) {
      return {
        ok: false,
        reason: '实习描述所在卡片的公司与 YAML 顺序不一致',
        actual,
        cardCompany: exact(controlValue(companyControl)),
        expectedCompany
      };
    }
    if (expectedTitle && titleControl && !compact(controlValue(titleControl)).includes(compact(expectedTitle))) {
      return {
        ok: false,
        reason: '实习描述所在卡片的职位与 YAML 顺序不一致',
        actual,
        cardTitle: exact(controlValue(titleControl)),
        expectedTitle
      };
    }
  }
  return {ok: true, actual};
}
"""


FILL_FIELDS_JS = """
(async items => {
  const normalize = text => String(text || '').replace(/\\s+/g, ' ').replace(/[：:]/g, '').trim().toLowerCase();
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const visible = el => !!(el && (el.offsetWidth || el.offsetHeight || el.getClientRects().length));
  const textFor = el => {
    const parts = [];
    if (el.id) {
      const label = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (label) parts.push(label.innerText || label.textContent || '');
    }
    let node = el;
    for (let depth = 0; node && depth < 4; depth += 1) {
      node = node.parentElement;
      if (node) parts.push(node.innerText || node.textContent || '');
    }
    return normalize(parts.join(' '));
  };
  const clickMatchingOption = async (el, value) => {
    const wanted = normalize(value);
    el.click();
    await sleep(250);
    const candidates = Array.from(document.querySelectorAll('[role=option], .ant-select-item-option, .el-select-dropdown__item, li, div, span'))
      .filter(visible)
      .map(node => ({ node, text: normalize(node.innerText || node.textContent || '') }))
      .filter(item => item.text && item.text.length <= 80);
    const found = candidates.find(item => item.text === wanted || item.text.includes(wanted) || wanted.includes(item.text));
    if (!found) return false;
    found.node.click();
    await sleep(100);
    return true;
  };
  const clickChoice = (el, value) => {
    const wanted = normalize(value);
    const yesWords = ['是', '接受', '有', 'yes', 'true'];
    const noWords = ['否', '不接受', '无', 'no', 'false'];
    if ((el.getAttribute('type') || '').toLowerCase() === 'checkbox' && yesWords.includes(wanted)) {
      if (!el.checked) el.click();
      return true;
    }
    if ((el.getAttribute('type') || '').toLowerCase() === 'checkbox' && noWords.includes(wanted)) {
      if (el.checked) el.click();
      return true;
    }
    const group = el.name
      ? Array.from(document.querySelectorAll(`input[name="${CSS.escape(el.name)}"]`))
      : [el];
    const wantedWords = yesWords.includes(wanted) ? yesWords : (noWords.includes(wanted) ? noWords : [wanted]);
    const option = group.find(input => {
      const text = textFor(input);
      return wantedWords.some(word => text.includes(normalize(word)));
    });
    if (!option) return false;
    option.click();
    return true;
  };
  const parseDate = value => {
    const text = String(value || '').trim();
    const match = text.match(/(\\d{4})\\D+(\\d{1,2})(?:\\D+(\\d{1,2}))?/);
    if (!match) return null;
    return {
      year: match[1],
      month: String(Number(match[2] || 1)).padStart(2, '0'),
      day: match[3] ? String(Number(match[3])).padStart(2, '0') : ''
    };
  };
  const setNativeValue = (el, value) => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const descriptor = Object.getOwnPropertyDescriptor(proto, 'value');
    el.focus();
    if (descriptor && descriptor.set) descriptor.set.call(el, value);
    else el.value = value;
    try {
      el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: String(value || '') }));
    } catch (error) {
      el.dispatchEvent(new Event('input', { bubbles: true }));
    }
    el.dispatchEvent(new Event('change', { bubbles: true }));
    el.dispatchEvent(new Event('blur', { bubbles: true }));
  };
  const failed = [];
  let filled = 0;
  for (const item of items) {
    if (item.type === 'date_group') {
      const parsed = parseDate(item.value);
      if (!parsed) {
        failed.push({ id: item.id, label: item.label, reason: '日期格式无法解析' });
        continue;
      }
      let ok = true;
      for (const [part, id] of Object.entries(item.ids || {})) {
        if (!parsed[part]) continue;
        const el = document.querySelector(`[data-caa-id="${CSS.escape(id)}"]`);
        if (!el) {
          ok = false;
          failed.push({ id, label: item.label, reason: `${part} 控件已消失` });
          continue;
        }
        setNativeValue(el, parsed[part]);
        el.style.outline = '2px solid #16a34a';
        el.style.outlineOffset = '2px';
      }
      if (ok) filled += 1;
      continue;
    }
    let el = document.querySelector(`[data-caa-id="${CSS.escape(item.id)}"]`);
    if (!el) {
      failed.push({ id: item.id, label: item.label, reason: '控件已消失，请重新扫描' });
      continue;
    }
    if (item.path === 'basic.phone') {
      const root = el.closest('.form-item, .ant-form-item, .el-form-item, .ud-formily-item, .atsx-form-item') || el.parentElement || document;
      const phoneInput = Array.from(root.querySelectorAll('input:not([type=hidden])'))
        .filter(visible)
        .find(input => /手机|手机号|手机号码|请输入手机号|mobile|phone/i.test([
          input.getAttribute('placeholder') || '',
          input.getAttribute('aria-label') || '',
          input.parentElement?.innerText || ''
        ].join(' ')) && !/^\\+\\d{1,4}$/.test(input.value || ''));
      if (phoneInput) el = phoneInput;
    }
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    const selectLike = !!el.closest('.phoenix-select, .ud__select, .atsx-select, .ant-select, .el-select');
    try {
      if (type === 'checkbox' || type === 'radio') {
        if (!clickChoice(el, item.value)) {
          failed.push({ id: item.id, label: item.label, reason: '单选/复选选项未匹配' });
          continue;
        }
      } else if (selectLike) {
        const selected = await clickMatchingOption(el, item.value);
        if (!selected) {
          failed.push({ id: item.id, label: item.label, reason: '自定义下拉未提交可见候选，未直接写入 backing input' });
          continue;
        }
      } else if (el.readOnly) {
        const selected = await clickMatchingOption(el, item.value);
        if (!selected) {
          failed.push({ id: item.id, label: item.label, reason: '只读查询控件未提交可见候选，未移除 readonly 强写' });
          continue;
        }
      } else if (item.path !== 'basic.phone' && type === 'text' && (/^\\+\\d{1,4}$/.test(el.value || '') || (/\\+86|区号|country code/i.test(textFor(el)) && !/手机号|手机号码|请输入手机号/.test(textFor(el))))) {
        failed.push({ id: item.id, label: item.label, reason: '疑似手机号区号控件，已跳过' });
        continue;
      } else
      if (el.tagName === 'SELECT') {
        const wanted = normalize(item.value);
        const option = Array.from(el.options).find(opt => {
          const text = normalize(opt.textContent);
          return text === wanted || text.includes(wanted) || wanted.includes(text);
        });
        if (!option) {
          failed.push({ id: item.id, label: item.label, reason: '下拉选项未匹配' });
          continue;
        }
        el.value = option.value;
        el.dispatchEvent(new Event('change', { bubbles: true }));
      } else {
        setNativeValue(el, item.value);
      }
      el.style.outline = '2px solid #16a34a';
      el.style.outlineOffset = '2px';
      filled += 1;
    } catch (error) {
      failed.push({ id: item.id, label: item.label, reason: String(error) });
    }
  }
  return { filled, failed };
})
"""

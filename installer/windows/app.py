"""Drag-and-drop Windows installer for the Campus Apply skill."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml

try:
    from .resume_parser import ResumeParseError, SUPPORTED_SUFFIXES, parse_resume
except ImportError:  # PyInstaller/direct script execution
    from resume_parser import ResumeParseError, SUPPORTED_SUFFIXES, parse_resume


@dataclass(frozen=True)
class InstallResult:
    destination: Path
    backup: Path | None


@dataclass(frozen=True)
class AgentTarget:
    name: str
    destination: Path


def payload_root() -> Path:
    bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    bundled = bundle_root / "payload" / "campus-apply"
    return bundled if bundled.is_dir() else bundle_root


def detected_install_targets(home: Path | None = None) -> tuple[AgentTarget, ...]:
    override = os.environ.get("CAMPUS_APPLY_INSTALL_DIR", "").strip()
    if override:
        return (AgentTarget("测试 Agent", Path(override).expanduser().resolve()),)

    home = (home or Path.home()).resolve()
    candidates = (
        ("Codex", home / ".codex", home / ".agents" / "skills" / "campus-apply"),
        ("Claude Code", home / ".claude", home / ".claude" / "skills" / "campus-apply"),
        ("WorkBuddy", home / ".workbuddy", home / ".workbuddy" / "skills" / "campus-apply"),
    )
    targets = tuple(
        AgentTarget(name, destination.resolve())
        for name, marker, destination in candidates
        if marker.exists() or destination.exists()
    )
    if targets:
        return targets
    return (AgentTarget("Codex", (home / ".agents" / "skills" / "campus-apply").resolve()),)


def default_install_dir() -> Path:
    return detected_install_targets()[0].destination


def _copy_file(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.tmp")
    shutil.copy2(source, temporary)
    os.replace(temporary, destination)


def _write_yaml(destination: Path, data: dict) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
    os.close(handle)
    temporary = Path(temporary_name)
    try:
        temporary.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8")
        os.replace(temporary, destination)
        try:
            destination.chmod(0o600)
        except OSError:
            pass
    finally:
        if temporary.exists():
            temporary.unlink()


def _install_parsed_resume(resume: dict, destination: Path, source_root: Path) -> InstallResult:
    source_root = source_root.resolve()
    destination = destination.resolve()
    required = [
        source_root / "SKILL.md",
        source_root / "SOP.md",
        source_root / "agents" / "openai.yaml",
        source_root / "data" / "resume.example.yaml",
        source_root / "rules",
    ]
    missing = [str(path) for path in required if not path.exists()]
    if missing:
        raise RuntimeError("安装包不完整，请重新下载 CampusApply.exe。")

    _copy_file(source_root / "SKILL.md", destination / "SKILL.md")
    _copy_file(source_root / "agents" / "openai.yaml", destination / "agents" / "openai.yaml")
    _copy_file(source_root / "SOP.md", destination / "references" / "application-workflow.md")
    _copy_file(source_root / "data" / "resume.example.yaml", destination / "data" / "resume.example.yaml")
    for rule in sorted((source_root / "rules").glob("*.json")):
        _copy_file(rule, destination / "rules" / rule.name)

    resume_file = destination / "data" / "resume.yaml"
    backup: Path | None = None
    if resume_file.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        backup = destination / "data" / "backups" / f"resume-{stamp}.yaml"
        _copy_file(resume_file, backup)
    _write_yaml(resume_file, resume)
    return InstallResult(destination=destination, backup=backup)


def install(resume_path: Path, destination: Path | None = None, source_root: Path | None = None) -> InstallResult:
    source_root = (source_root or payload_root()).resolve()
    destination = (destination or default_install_dir()).resolve()
    return _install_parsed_resume(parse_resume(resume_path), destination, source_root)


def _choose_resume() -> Path | None:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        selected = filedialog.askopenfilename(
            title="选择简历",
            filetypes=[
                ("支持的简历", "*.pdf *.docx *.md *.markdown *.txt *.yaml *.yml *.json"),
                ("所有文件", "*.*"),
            ],
        )
        return Path(selected) if selected else None
    finally:
        root.destroy()


def _notify(title: str, message: str, *, error: bool = False) -> None:
    if os.environ.get("CAMPUS_APPLY_SILENT", "").strip() == "1":
        stream = sys.stderr if error else sys.stdout
        print(f"{title}: {message}", file=stream)
        return
    import tkinter as tk

    background = "#F4F7FB"
    surface = "#FFFFFF"
    text_primary = "#172033"
    text_secondary = "#5E6A7D"
    accent = "#D92D20" if error else "#2563EB"
    accent_soft = "#FEF3F2" if error else "#EFF6FF"

    root = tk.Tk()
    root.title(title)
    root.configure(bg=background)
    root.resizable(False, False)
    root.geometry("520x390")

    card = tk.Frame(root, bg=surface, highlightthickness=1, highlightbackground="#E2E8F0")
    card.place(x=24, y=22, width=472, height=344)

    tk.Label(
        card,
        text="CAMPUS APPLY",
        bg=surface,
        fg="#64748B",
        font=("Segoe UI", 9, "bold"),
    ).place(x=28, y=24)

    badge = tk.Canvas(card, width=54, height=54, bg=surface, highlightthickness=0)
    badge.place(x=28, y=58)
    badge.create_oval(2, 2, 52, 52, fill=accent_soft, outline="")
    if error:
        badge.create_line(19, 19, 35, 35, fill=accent, width=4, capstyle=tk.ROUND)
        badge.create_line(35, 19, 19, 35, fill=accent, width=4, capstyle=tk.ROUND)
    else:
        badge.create_line(16, 28, 24, 36, 39, 19, fill=accent, width=4, capstyle=tk.ROUND, joinstyle=tk.ROUND)

    tk.Label(
        card,
        text="安装失败" if error else "一切准备就绪",
        bg=surface,
        fg=text_primary,
        font=("Microsoft YaHei UI", 18, "bold"),
        anchor="w",
    ).place(x=98, y=63, width=330, height=30)
    tk.Label(
        card,
        text="请检查提示后重试" if error else "简历已解析，Skill 已安全安装",
        bg=surface,
        fg=text_secondary,
        font=("Microsoft YaHei UI", 9),
        anchor="w",
    ).place(x=98, y=95, width=330, height=22)

    tk.Label(
        card,
        text=message,
        bg=surface,
        fg=text_primary,
        font=("Microsoft YaHei UI", 10),
        justify="left",
        anchor="nw",
        wraplength=400,
    ).place(x=28, y=137, width=416, height=92)

    privacy = tk.Frame(card, bg=accent_soft)
    privacy.place(x=28, y=238, width=416, height=42)
    tk.Label(
        privacy,
        text="隐私保护",
        bg=accent_soft,
        fg=accent,
        font=("Microsoft YaHei UI", 9, "bold"),
    ).place(x=14, y=10)
    tk.Label(
        privacy,
        text="安装器不会上传你的简历",
        bg=accent_soft,
        fg=text_secondary,
        font=("Microsoft YaHei UI", 9),
    ).place(x=82, y=10)

    close_button = tk.Button(
        card,
        text="关闭" if error else "完成",
        command=root.destroy,
        bg=accent,
        fg="#FFFFFF",
        activebackground="#B42318" if error else "#1D4ED8",
        activeforeground="#FFFFFF",
        relief="flat",
        borderwidth=0,
        cursor="hand2",
        font=("Microsoft YaHei UI", 10, "bold"),
    )
    close_button.place(x=324, y=294, width=120, height=36)

    root.bind("<Return>", lambda _event: root.destroy())
    root.bind("<Escape>", lambda _event: root.destroy())
    root.update_idletasks()
    left = max(0, (root.winfo_screenwidth() - root.winfo_width()) // 2)
    top = max(0, (root.winfo_screenheight() - root.winfo_height()) // 2)
    root.geometry(f"+{left}+{top}")
    root.lift()
    root.attributes("-topmost", True)
    root.after(350, lambda: root.attributes("-topmost", False))
    auto_close = os.environ.get("CAMPUS_APPLY_DIALOG_AUTOCLOSE_MS", "").strip()
    if auto_close.isdigit():
        root.after(max(1, int(auto_close)), root.destroy)
    close_button.focus_set()
    root.mainloop()


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    resume_path = Path(arguments[0]) if arguments else _choose_resume()
    if resume_path is None:
        return 0
    try:
        if resume_path.suffix.lower() not in SUPPORTED_SUFFIXES:
            raise ResumeParseError("仅支持 PDF、DOCX、Markdown、TXT、YAML 和 JSON 简历。")
        resume = parse_resume(resume_path)
        targets = detected_install_targets()
        results = [_install_parsed_resume(resume, target.destination, payload_root()) for target in targets]
        agent_names = "、".join(target.name for target in targets)
        backup_message = "\n旧简历已在本机备份。" if any(result.backup for result in results) else ""
        _notify(
            "Campus Apply",
            f"已安装到：{agent_names}{backup_message}\n\n"
            "请重启 Agent，新建对话后直接说：\n"
            "投递这个岗位：粘贴岗位链接",
        )
        return 0
    except (OSError, RuntimeError, ResumeParseError) as error:
        _notify("Campus Apply", str(error), error=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

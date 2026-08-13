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


def payload_root() -> Path:
    bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    bundled = bundle_root / "payload" / "campus-apply"
    return bundled if bundled.is_dir() else bundle_root


def default_install_dir() -> Path:
    override = os.environ.get("CAMPUS_APPLY_INSTALL_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return (Path.home() / ".agents" / "skills" / "campus-apply").resolve()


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


def install(resume_path: Path, destination: Path | None = None, source_root: Path | None = None) -> InstallResult:
    source_root = (source_root or payload_root()).resolve()
    destination = (destination or default_install_dir()).resolve()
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

    resume = parse_resume(resume_path)
    _copy_file(source_root / "SKILL.md", destination / "SKILL.md")
    _copy_file(source_root / "agents" / "openai.yaml", destination / "agents" / "openai.yaml")
    _copy_file(source_root / "SOP.md", destination / "references" / "application-workflow.md")
    _copy_file(source_root / "data" / "resume.example.yaml", destination / "data" / "resume.example.yaml")
    for rule in sorted((source_root / "rules").glob("*.json")):
        _copy_file(rule, destination / "rules" / rule.name)

    resume_file = destination / "data" / "resume.yaml"
    backup: Path | None = None
    if resume_file.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        backup = destination / "data" / "backups" / f"resume-{stamp}.yaml"
        _copy_file(resume_file, backup)
    _write_yaml(resume_file, resume)
    return InstallResult(destination=destination, backup=backup)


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
    from tkinter import messagebox

    root = tk.Tk()
    root.withdraw()
    try:
        (messagebox.showerror if error else messagebox.showinfo)(title, message)
    finally:
        root.destroy()


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    resume_path = Path(arguments[0]) if arguments else _choose_resume()
    if resume_path is None:
        return 0
    try:
        if resume_path.suffix.lower() not in SUPPORTED_SUFFIXES:
            raise ResumeParseError("仅支持 PDF、DOCX、Markdown、TXT、YAML 和 JSON 简历。")
        result = install(resume_path)
        backup_message = "\n旧简历已自动备份。" if result.backup else ""
        _notify(
            "Campus Apply 安装完成",
            "Skill 和私有简历已安装。"
            f"{backup_message}\n\n请重启 Agent，然后直接说：\n投递这个岗位：<岗位链接>",
        )
        return 0
    except (OSError, RuntimeError, ResumeParseError) as error:
        _notify("Campus Apply 安装失败", str(error), error=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

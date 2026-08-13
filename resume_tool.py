"""Initialize, import, and validate the user's private local resume library."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml


APP_DIR = Path(__file__).resolve().parent
DEFAULT_RESUME = APP_DIR / "data" / "resume.yaml"
EXAMPLE_RESUME = APP_DIR / "data" / "resume.example.yaml"

MAPPING_FIELDS = {
    "basic",
    "emergency_contact",
    "preferences",
    "skills",
    "languages",
    "links",
    "portfolio",
    "defaults",
    "gaokao",
    "disclosures",
    "application_answers",
    "self_evaluation_versions",
}
LIST_FIELDS = {
    "family_members",
    "education",
    "internships",
    "projects",
    "awards",
    "training",
    "certificates",
    "certificate_details",
    "campus_experiences",
    "todo",
}


class ResumeToolError(RuntimeError):
    """A user-facing deterministic import or validation error."""


def _parse_yaml(text: str, source_label: str) -> Any:
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ResumeToolError(f"YAML 解析失败（{source_label}）：{error}") from error


def _parse_json(text: str, source_label: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ResumeToolError(f"JSON 解析失败（{source_label}）：{error}") from error


def _extract_markdown_payload(text: str, source_label: str) -> Any:
    front_matter = re.match(r"\A\ufeff?\s*---\s*\r?\n(.*?)\r?\n---(?:\s*\r?\n|\s*\Z)", text, re.S)
    if front_matter:
        return _parse_yaml(front_matter.group(1), f"{source_label} front matter")

    blocks = re.findall(r"```(yaml|yml|json)\s*\r?\n(.*?)```", text, re.I | re.S)
    if not blocks:
        raise ResumeToolError(
            "Markdown 中没有找到 YAML/JSON 代码块或 YAML front matter。"
            "自由文本简历需由用户明确指定后，再按 data/resume.example.yaml 映射；工具不会猜测。"
        )
    if len(blocks) != 1:
        raise ResumeToolError("Markdown 中存在多个 YAML/JSON 代码块，无法确定要导入哪一个。")
    language, payload = blocks[0]
    if language.lower() == "json":
        return _parse_json(payload, f"{source_label} code block")
    return _parse_yaml(payload, f"{source_label} code block")


def load_source(path: Path) -> Any:
    if not path.is_file():
        raise ResumeToolError(f"没有找到导入文件：{path}")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise ResumeToolError(f"导入文件必须是 UTF-8 文本：{path}") from error

    suffix = path.suffix.lower()
    if suffix in {".yaml", ".yml"}:
        return _parse_yaml(text, str(path))
    if suffix == ".json":
        return _parse_json(text, str(path))
    if suffix in {".md", ".markdown"}:
        return _extract_markdown_payload(text, str(path))
    raise ResumeToolError("只支持 .yaml、.yml、.json、.md 或 .markdown 导入。")


def _filled_scalar_count(value: Any) -> int:
    if isinstance(value, dict):
        return sum(_filled_scalar_count(item) for item in value.values())
    if isinstance(value, list):
        return sum(_filled_scalar_count(item) for item in value)
    if value is None or isinstance(value, bool):
        return int(isinstance(value, bool))
    return int(bool(str(value).strip()))


def validate_resume(data: Any) -> tuple[list[str], list[str], dict[str, int]]:
    errors: list[str] = []
    warnings: list[str] = []
    summary: dict[str, int] = {}

    if not isinstance(data, dict):
        return ["简历库顶层必须是 YAML/JSON 对象。"], warnings, summary

    for field in sorted(MAPPING_FIELDS):
        if field in data and data[field] is not None and not isinstance(data[field], dict):
            errors.append(f"{field} 必须是对象。")

    for field in sorted(LIST_FIELDS):
        value = data.get(field)
        if value is None:
            continue
        if not isinstance(value, list):
            errors.append(f"{field} 必须是列表。")
            continue
        summary[field] = len(value)
        if field != "todo" and any(not isinstance(item, dict) for item in value):
            errors.append(f"{field} 的每个记录必须是对象。")

    basic = data.get("basic")
    if not isinstance(basic, dict):
        warnings.append("缺少 basic 基本信息对象。")
    else:
        if not str(basic.get("name") or "").strip():
            warnings.append("缺少 basic.name。")
        if not str(basic.get("phone") or "").strip() and not str(basic.get("email") or "").strip():
            warnings.append("缺少 basic.phone 和 basic.email。")

    filled_count = _filled_scalar_count(data)
    summary["filled_scalars"] = filled_count
    if filled_count == 0:
        errors.append("简历库没有任何已填写的值。")
    return errors, warnings, summary


def _atomic_write_yaml(destination: Path, data: dict[str, Any]) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent)
    )
    os.close(handle)
    temporary = Path(temporary_name)
    try:
        temporary.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000),
            encoding="utf-8",
        )
        os.replace(temporary, destination)
        try:
            destination.chmod(0o600)
        except OSError:
            pass
    finally:
        if temporary.exists():
            temporary.unlink()


def import_resume(source: Path, destination: Path, *, force: bool = False) -> dict[str, int]:
    source = source.expanduser().resolve()
    destination = destination.expanduser().resolve()
    if source == destination:
        raise ResumeToolError("导入源和输出路径不能相同。")
    if destination.exists() and not force:
        raise ResumeToolError(f"输出文件已存在：{destination}。如需覆盖，显式传入 --force。")

    data = load_source(source)
    errors, _warnings, summary = validate_resume(data)
    if errors:
        raise ResumeToolError("导入数据校验失败：" + " ".join(errors))
    _atomic_write_yaml(destination, data)
    return summary


def initialize_resume(destination: Path, *, force: bool = False) -> None:
    destination = destination.expanduser().resolve()
    if destination.exists() and not force:
        raise ResumeToolError(f"输出文件已存在：{destination}。如需覆盖，显式传入 --force。")
    if not EXAMPLE_RESUME.is_file():
        raise ResumeToolError(f"没有找到公开模板：{EXAMPLE_RESUME}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    text = EXAMPLE_RESUME.read_text(encoding="utf-8")
    handle, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent)
    )
    os.close(handle)
    temporary = Path(temporary_name)
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, destination)
        try:
            destination.chmod(0o600)
        except OSError:
            pass
    finally:
        if temporary.exists():
            temporary.unlink()


def check_resume(path: Path) -> tuple[list[str], list[str], dict[str, int]]:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise ResumeToolError(f"没有找到本地简历库：{path}")
    data = _parse_yaml(path.read_text(encoding="utf-8"), str(path))
    return validate_resume(data)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Initialize, import, and validate private resume.yaml data.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="Create a local resume.yaml from the blank public template.")
    init_parser.add_argument("--output", type=Path, default=DEFAULT_RESUME)
    init_parser.add_argument("--force", action="store_true", help="Replace an existing output file.")

    import_parser = subparsers.add_parser("import", help="Import structured YAML/JSON/Markdown resume data.")
    import_parser.add_argument("source", type=Path)
    import_parser.add_argument("--output", type=Path, default=DEFAULT_RESUME)
    import_parser.add_argument("--force", action="store_true", help="Replace an existing output file.")

    check_parser = subparsers.add_parser("check", help="Validate a local resume file without printing its values.")
    check_parser.add_argument("path", nargs="?", type=Path, default=DEFAULT_RESUME)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "init":
            initialize_resume(args.output, force=args.force)
            print(f"已创建本地模板：{args.output.expanduser().resolve()}")
            print("请填写或映射你自己的信息，然后运行 `python resume_tool.py check`。")
            return 0

        if args.command == "import":
            summary = import_resume(args.source, args.output, force=args.force)
            print(f"已导入本地简历库：{args.output.expanduser().resolve()}")
            print(f"校验通过；已填写标量数：{summary.get('filled_scalars', 0)}。未输出任何简历值。")
            return 0

        errors, warnings, summary = check_resume(args.path)
        for message in errors:
            print(f"ERROR: {message}", file=sys.stderr)
        for message in warnings:
            print(f"WARNING: {message}")
        if errors:
            return 2
        print(
            "简历库格式校验通过；"
            f"已填写标量数：{summary.get('filled_scalars', 0)}；"
            f"警告数：{len(warnings)}。未输出任何简历值。"
        )
        return 0
    except (OSError, ResumeToolError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

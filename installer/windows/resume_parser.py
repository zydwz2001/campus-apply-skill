"""Local, conservative resume extraction for the drag-and-drop installer."""

from __future__ import annotations

import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import yaml
from pypdf import PdfReader


SUPPORTED_SUFFIXES = {".pdf", ".docx", ".md", ".markdown", ".txt", ".yaml", ".yml", ".json"}
MAX_SOURCE_CHARS = 200_000

SECTION_PATTERNS = {
    "education": re.compile(r"^(?:教育背景|教育经历|学习经历|education)$", re.I),
    "internships": re.compile(r"^(?:实习经历|工作经历|工作经验|职业经历|experience|work experience)$", re.I),
    "projects": re.compile(r"^(?:项目经历|项目经验|主要项目|projects?)$", re.I),
    "awards": re.compile(r"^(?:奖项荣誉|获奖经历|荣誉奖项|奖项|awards?|honors?)$", re.I),
    "campus": re.compile(r"^(?:校园经历|校内经历|学生工作|campus experience)$", re.I),
    "skills": re.compile(r"^(?:专业技能|技能特长|技能|专业能力|skills?)$", re.I),
    "languages": re.compile(r"^(?:语言能力|外语能力|语言|languages?)$", re.I),
    "summary": re.compile(r"^(?:自我评价|个人总结|个人介绍|自我介绍|summary|profile)$", re.I),
}

DATE_RE = re.compile(r"(?<!\d)(20\d{2}|19\d{2})[./年-]?(0?[1-9]|1[0-2])?(?:月)?")
URL_RE = re.compile(r"https?://[^\s<>《》]+", re.I)
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d[-\s]?(?:\d{4}|\*{4})[-\s]?\d{4}(?!\d)")


class ResumeParseError(RuntimeError):
    """A user-facing resume extraction error."""


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ResumeParseError("文本编码无法识别，请另存为 UTF-8 后重试。")


def _read_docx(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            document = archive.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile) as error:
        raise ResumeParseError("该 DOCX 文件无法解析，请用 Word 重新另存后再试。") from error

    root = ElementTree.fromstring(document)
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    lines: list[str] = []
    for paragraph in root.iter(namespace + "p"):
        parts: list[str] = []
        for node in paragraph.iter():
            if node.tag == namespace + "t":
                parts.append(node.text or "")
            elif node.tag == namespace + "tab":
                parts.append("\t")
            elif node.tag in {namespace + "br", namespace + "cr"}:
                parts.append("\n")
        value = "".join(parts).strip()
        if value:
            lines.append(value)
    return "\n".join(lines)


def _read_pdf(path: Path) -> str:
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as error:  # pypdf exposes several encryption-specific errors
                raise ResumeParseError("简历 PDF 已加密，请先导出一份无密码 PDF。") from error
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    except ResumeParseError:
        raise
    except Exception as error:
        raise ResumeParseError("该 PDF 无法读取，请确认文件完整且不需要密码。") from error


def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ResumeParseError("仅支持 PDF、DOCX、Markdown、TXT、YAML 和 JSON 简历。")
    if suffix == ".pdf":
        text = _read_pdf(path)
    elif suffix == ".docx":
        text = _read_docx(path)
    else:
        text = _read_text(path)
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ResumeParseError("没有提取到文字。如果是扫描版 PDF，请先转为可选中文字的 PDF。")
    return text[:MAX_SOURCE_CHARS]


def _clean_heading(value: str) -> str:
    return re.sub(r"[\s:：|/\\_—–\-]+", "", value.strip()).lower()


def split_sections(text: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        heading = _clean_heading(line)
        matched = next(
            (name for name, pattern in SECTION_PATTERNS.items() if len(heading) <= 30 and pattern.fullmatch(heading)),
            None,
        )
        if matched:
            current = matched
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(raw_line.rstrip())
    return {name: "\n".join(lines).strip() for name, lines in sections.items() if any(x.strip() for x in lines)}


def _labeled_value(text: str, labels: tuple[str, ...], max_length: int = 80) -> str:
    alternation = "|".join(re.escape(label) for label in labels)
    match = re.search(rf"(?:^|\n)\s*(?:{alternation})\s*[:：\t ]+([^\n]{{1,{max_length}}})", text, re.I)
    return match.group(1).strip(" |,，;；") if match else ""


def _guess_name(text: str) -> str:
    explicit = _labeled_value(text, ("姓名", "name"), 40)
    if explicit:
        return explicit
    blocked = re.compile(r"(简历|求职|个人|resume|curriculum|vitae|@|https?://|\d)", re.I)
    for raw_line in text.splitlines()[:12]:
        line = raw_line.strip(" \t|,，;；")
        if not line or blocked.search(line):
            continue
        if re.fullmatch(r"[一-鿿·]{2,6}", line):
            return line
        if re.fullmatch(r"[A-Za-z][A-Za-z .'-]{2,39}", line) and 1 < len(line.split()) <= 5:
            return line
    return ""


def _dates(value: str) -> list[str]:
    dates: list[str] = []
    for year, month in DATE_RE.findall(value):
        item = year + (f"-{int(month):02d}" if month else "")
        if item not in dates:
            dates.append(item)
    return dates


def _institution_name(line: str) -> str:
    match = re.search(r"([一-鿿A-Za-z·&()（）\- ]{2,60}?(?:大学|学院|University|College|School))", line, re.I)
    return re.sub(r"^\s*(?:19|20)\d{2}.*?\s+", "", match.group(1)).strip() if match else ""


def _education_records(section: str) -> list[dict[str, Any]]:
    lines = [line.strip(" •·●○-") for line in section.splitlines() if line.strip()]
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, line in enumerate(lines):
        school = _institution_name(line)
        if not school or school.lower() in seen:
            continue
        seen.add(school.lower())
        context = " ".join(lines[max(0, index - 1) : min(len(lines), index + 3)])
        dates = _dates(context)
        degree_match = re.search(r"(博士|硕士|本科|学士|大专|高中|Ph\.?D\.?|Master|Bachelor)", context, re.I)
        major = _labeled_value("\n" + context, ("专业", "major"), 50)
        records.append(
            {
                "school": school,
                "college": "",
                "major": major,
                "degree": degree_match.group(1) if degree_match else "",
                "education_level": degree_match.group(1) if degree_match else "",
                "start_date": dates[0] if dates else "",
                "end_date": dates[1] if len(dates) > 1 else "",
            }
        )
    return records


def _experience_records(section: str, kind: str) -> list[dict[str, Any]]:
    blocks = [block.strip() for block in re.split(r"\n\s*\n+", section) if block.strip()]
    if len(blocks) == 1:
        lines = [line.strip() for line in section.splitlines() if line.strip()]
        starts = [i for i, line in enumerate(lines) if DATE_RE.search(line) and len(line) < 140]
        if len(starts) > 1:
            blocks = ["\n".join(lines[start : starts[pos + 1] if pos + 1 < len(starts) else len(lines)]) for pos, start in enumerate(starts)]
    records: list[dict[str, Any]] = []
    for block in blocks[:12]:
        lines = [line.strip(" •·●○-") for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        dates = _dates(block)
        descriptions = lines[1:] if len(lines) > 1 else lines
        if kind == "internships":
            title_match = re.search(r"((?:产品|市场|运营|技术|研发|数据|算法|咨询|设计|人力|财务|审计)[^\s|,，;；]{0,12}(?:实习生|实习|助理|经理|工程师)|intern|manager|engineer|analyst)", block, re.I)
            records.append(
                {
                    "company": re.sub(DATE_RE, "", lines[0]).strip(" |,，;；"),
                    "title": title_match.group(1) if title_match else "",
                    "start_date": dates[0] if dates else "",
                    "end_date": dates[1] if len(dates) > 1 else "",
                    "description": descriptions,
                }
            )
        else:
            records.append(
                {
                    "name": re.sub(DATE_RE, "", lines[0]).strip(" |,，;；"),
                    "role": "",
                    "start_date": dates[0] if dates else "",
                    "end_date": dates[1] if len(dates) > 1 else "",
                    "link": next(iter(URL_RE.findall(block)), ""),
                    "description": descriptions,
                }
            )
    return records


def _award_records(section: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    for line in (value.strip(" •·●○-") for value in section.splitlines()):
        if not line:
            continue
        dates = _dates(line)
        records.append({"name": line, "date": dates[0] if dates else "", "level": "", "description": ""})
    return records[:30]


def build_resume(text: str, source_name: str, source_type: str) -> dict[str, Any]:
    sections = split_sections(text)
    email_match = EMAIL_RE.search(text)
    phone_match = PHONE_RE.search(text)
    urls = URL_RE.findall(text)
    birth = _labeled_value(text, ("出生日期", "出生年月", "生日", "birth"), 30)

    github = next((url for url in urls if "github.com" in url.lower()), "")
    linkedin = next((url for url in urls if "linkedin.com" in url.lower()), "")
    other_urls = [url for url in urls if url not in {github, linkedin}]
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    resume: dict[str, Any] = {
        "_import": {
            "parser": "campus-apply-local-v1",
            "parsed_at": now,
            "source_filename": source_name,
            "source_type": source_type,
            "needs_agent_review": True,
        },
        "_source": {"text": text, "sections": sections},
        "basic": {
            "name": _guess_name(text),
            "english_name": "",
            "gender": _labeled_value(text, ("性别", "gender"), 10),
            "birth_date": birth,
            "phone": phone_match.group(0) if phone_match else "",
            "email": email_match.group(0) if email_match else "",
            "current_country": "",
            "current_city": _labeled_value(text, ("所在城市", "现居地", "居住地", "city"), 30),
            "nationality": _labeled_value(text, ("国籍", "nationality"), 30),
            "native_place": _labeled_value(text, ("籍贯", "native place"), 30),
            "political_status": _labeled_value(text, ("政治面貌",), 30),
            "wechat": _labeled_value(text, ("微信", "wechat"), 50),
        },
        "preferences": {"source": "", "target_role": "", "target_cities": []},
        "education": _education_records(sections.get("education", "")),
        "internships": _experience_records(sections.get("internships", ""), "internships"),
        "projects": _experience_records(sections.get("projects", ""), "projects"),
        "awards": _award_records(sections.get("awards", "")),
        "campus_experiences": [],
        "skills": {"summary": sections.get("skills", "")},
        "language_summary": sections.get("languages", ""),
        "links": {
            "portfolio": other_urls[0] if other_urls else "",
            "github": github,
            "linkedin": linkedin,
            "personal_site": other_urls[0] if other_urls else "",
        },
        "portfolio": {"link": other_urls[0] if other_urls else "", "description": "", "items": []},
        "summary": sections.get("summary", ""),
        "todo": [],
    }
    return resume


def parse_resume(path: Path) -> dict[str, Any]:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise ResumeParseError("没有找到拖入的简历文件。")
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ResumeParseError("仅支持 PDF、DOCX、Markdown、TXT、YAML 和 JSON 简历。")

    if suffix in {".yaml", ".yml", ".json"}:
        text = _read_text(path)
        try:
            payload = json.loads(text) if suffix == ".json" else yaml.safe_load(text)
        except (json.JSONDecodeError, yaml.YAMLError) as error:
            raise ResumeParseError("结构化简历格式无法解析。") from error
        if not isinstance(payload, dict):
            raise ResumeParseError("结构化简历顶层必须是对象。")
        metadata = dict(payload.get("_import") or {})
        metadata.update(
            {
                "parser": "campus-apply-structured-v1",
                "parsed_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "source_filename": path.name,
                "source_type": suffix.lstrip("."),
                "needs_agent_review": False,
            }
        )
        payload["_import"] = metadata
        return payload

    text = extract_text(path)
    return build_resume(text, path.name, suffix.lstrip("."))

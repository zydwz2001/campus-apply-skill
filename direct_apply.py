#!/usr/bin/env python3
import argparse
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

from browser_agent import BrowserAgent, default_resume_path, get_path, load_resume, value_to_string
from platform_adapters import HotjobAdapter


APP_DIR = Path(__file__).resolve().parent
RULES_DIR = APP_DIR / "rules"
REPORTS_DIR = APP_DIR / "reports"
WORKFLOW_TIMING_FILENAME = ".caa-workflow-timing.json"
SECTION_PATH_PREFIXES = {
    "education": ("education.",),
    "internships": ("internships.",),
    "work": ("work.",),
    "projects": ("projects.",),
    "awards": ("awards.",),
    "campus": ("campus_experiences.",),
    "languages": ("languages.", "language_summary"),
    # User preference: version 1 (product_self_evaluation) is the default.
    "self_evaluation": ("product_self_evaluation",),
    "preferences": ("preferences.",),
    "skills": ("skills.",),
    "hobbies": ("basic.hobbies",),
    "family": ("family_members.",),
}


class WorkflowClock:
    """Persist timing across short CLI invocations and manual checkpoints."""

    def __init__(self, profile_dir, job_url, now=None):
        self.profile_dir = Path(profile_dir).expanduser().resolve()
        self.path = self.profile_dir / WORKFLOW_TIMING_FILENAME
        self.job_url = str(job_url or "")
        self._now = now or time.time
        self.invocation_started_at = self._now()
        self.current_recovery_seconds = 0.0
        self.state = self._load_or_create()
        checkpoint = self.state.pop("checkpoint", None) or {}
        if checkpoint.get("startedAt"):
            waited = max(0.0, self.invocation_started_at - float(checkpoint["startedAt"]))
            self.state["durations"]["manual_wait"] += waited
            self.state["lastCompletedCheckpoint"] = checkpoint.get("kind")
        self._save()

    def _new_state(self):
        now = self.invocation_started_at
        return {
            "version": 1,
            "jobUrl": self.job_url,
            "startedAt": now,
            "updatedAt": now,
            "status": "active",
            "durations": {
                "active_automation": 0.0,
                "manual_wait": 0.0,
                "recovery": 0.0,
            },
        }

    def _load_or_create(self):
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return self._new_state()
        if state.get("jobUrl") != self.job_url or state.get("status") == "complete":
            return self._new_state()
        durations = state.setdefault("durations", {})
        for key in ["active_automation", "manual_wait", "recovery"]:
            durations[key] = float(durations.get(key, 0.0) or 0.0)
        return state

    def _save(self):
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.state["updatedAt"] = self._now()
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def add_recovery(self, seconds):
        self.current_recovery_seconds += max(0.0, float(seconds or 0.0))

    def _finish_invocation(self):
        now = self._now()
        elapsed = max(0.0, now - self.invocation_started_at)
        recovery = min(elapsed, self.current_recovery_seconds)
        self.state["durations"]["recovery"] += recovery
        self.state["durations"]["active_automation"] += max(0.0, elapsed - recovery)
        self.invocation_started_at = now
        self.current_recovery_seconds = 0.0
        return now

    def checkpoint(self, kind):
        now = self._finish_invocation()
        self.state["status"] = "waiting"
        self.state["checkpoint"] = {"kind": kind, "startedAt": now}
        self._save()

    def finish(self, status="complete"):
        now = self._finish_invocation()
        self.state.pop("checkpoint", None)
        self.state["status"] = status
        if status == "complete":
            self.state["completedAt"] = now
        self._save()

    def snapshot(self, browser_started_at=None):
        now = self._now()
        durations = dict(self.state.get("durations") or {})
        if self.state.get("status") == "active":
            elapsed = max(0.0, now - self.invocation_started_at)
            recovery = min(elapsed, self.current_recovery_seconds)
            durations["recovery"] = durations.get("recovery", 0.0) + recovery
            durations["active_automation"] = durations.get("active_automation", 0.0) + max(0.0, elapsed - recovery)
        started_at = float(self.state.get("startedAt") or now)
        browser_started_at = float(browser_started_at or now)
        return {
            "activeAutomationSeconds": round(float(durations.get("active_automation", 0.0)), 2),
            "manualWaitSeconds": round(float(durations.get("manual_wait", 0.0)), 2),
            "recoverySeconds": round(float(durations.get("recovery", 0.0)), 2),
            "browserResidencySeconds": round(max(0.0, now - browser_started_at), 2),
            "wallClockSeconds": round(max(0.0, now - started_at), 2),
            "status": self.state.get("status", "active"),
        }


class Runner:
    def __init__(
        self,
        resume_path,
        fill_review_paths=None,
        fill_experience_dates=False,
        fill_education_levels=False,
        one_pass=True,
        timing_clock=None,
        session_id=None,
        profile_dir=None,
        report_dir=None,
    ):
        self.resume_path = str(Path(resume_path or default_resume_path()).expanduser())
        self.fill_review_paths = set(fill_review_paths or [])
        self.fill_experience_dates = bool(fill_experience_dates)
        self.fill_education_levels = bool(fill_education_levels)
        self.logs = []
        self.agent = BrowserAgent(
            self.log,
            one_pass=one_pass,
            profile_dir=profile_dir,
            session_id=session_id,
        )
        self.report_dir = (
            Path(report_dir).expanduser().resolve()
            if report_dir
            else REPORTS_DIR / "sessions" / self.agent.session_key
        )
        self.plan = []
        self.expanded_sections = []
        self.trimmed_sections = []
        self.section_diagnostics = []
        self.last_fill_result = {}
        self.save_result = {}
        self.final_audit_result = {}
        self.quality_gate_result = {}
        self.repair_rounds = []
        self.portfolio_project_fallback = False
        self.preflight_resume_gaps = []
        self.report_written = False
        self.timing_clock = timing_clock

    def log(self, message):
        line = f"[{time.strftime('%H:%M:%S')}] {message}"
        self.logs.append(line)
        print(line, flush=True)

    def rule_key(self):
        try:
            url = self.agent.page_state().get("url", "")
        except Exception:
            url = ""
        host = urllib.parse.urlparse(url).hostname or "default"
        return host.replace(":", "_")

    def rule_path(self):
        RULES_DIR.mkdir(exist_ok=True)
        return RULES_DIR / f"{self.rule_key()}.json"

    def load_rules(self):
        path = self.rule_path()
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def resume_values(self):
        resume = load_resume(self.resume_path)
        values = {}

        def walk(value, prefix):
            if isinstance(value, dict):
                for key, child in value.items():
                    walk(child, f"{prefix}.{key}" if prefix else key)
            elif isinstance(value, list):
                for index, child in enumerate(value):
                    walk(child, f"{prefix}.{index}" if prefix else str(index))
            else:
                text = value_to_string(value)
                if text:
                    values[prefix] = text

        walk(resume, "")
        return values

    def _normalized_value(self, path, values, transform=""):
        value = values.get(path, "")
        if transform in {"witness_name", "witness_phone"}:
            parts = [part.strip() for part in re.split(r"[,，]", value, maxsplit=1)]
            if not value or value.strip() in {"无", "none", "None"}:
                return ""
            if transform == "witness_name":
                return parts[0] if parts else ""
            return parts[1] if len(parts) > 1 else ""
        if path in {"basic.height", "basic.weight"}:
            match = re.search(r"\d+(?:\.\d+)?", value)
            return match.group(0) if match else value
        return value

    def apply_rules(self, plan):
        rules = self.load_rules()
        field_rules = rules.get("fields", rules) if isinstance(rules, dict) else {}
        values = self.resume_values()
        applied = 0
        if field_rules:
            for item in plan:
                if item.get("action") == "skip" and any(
                    token in (item.get("reason") or "")
                    for token in ["默认不填写", "不等于经历描述", "不自动填写", "需要人工确认"]
                ):
                    continue
                rule = field_rules.get(item.get("signature"))
                if not rule:
                    continue
                action = rule.get("action") or "review"
                path = rule.get("path") or ""
                if self._is_internship_description_field(item) and not re.fullmatch(
                    r"internships\.\d+\.description", path
                ):
                    item["action"] = "review"
                    item["reason"] = (
                        "planner defect：实习描述只能映射到 internships.N.description；"
                        "已阻止跨字段改写"
                    )
                    continue
                item["action"] = action
                item["path"] = path
                item["valueTransform"] = rule.get("transform") or ""
                item["value"] = (
                    self._normalized_value(path, values, item["valueTransform"])
                    if path
                    else ""
                )
                if action == "fill":
                    item["reason"] = "使用已保存规则"
                elif action == "skip":
                    item["reason"] = "已保存为不填写"
                else:
                    item["reason"] = "使用已保存规则，人工检查"
                applied += 1
        if applied:
            self.log(f"已应用本网站规则：{applied} 条。")
        promoted = self.promote_confirmed_fields(plan, values)
        if promoted:
            self.log(f"已按本次明确要求放开填写：{promoted} 项。")
        rejected = self.reject_unsafe_section_mappings(plan)
        if rejected:
            self.log(f"已拦截跨 section 的高风险映射：{rejected} 项，降级为人工确认。")
        inconsistent = self.reject_inconsistent_repeated_mappings(plan)
        if inconsistent:
            self.log(f"已拦截重复路径或错卡映射：{inconsistent} 项，降级为人工确认。")
        semantic = self.reject_semantic_label_mappings(plan, values)
        if semantic:
            self.log(f"已拦截字段标签与来源路径语义冲突：{semantic} 项，降级为人工确认。")
        return plan

    @staticmethod
    def _is_internship_description_field(item):
        if item.get("section") != "internships":
            return False
        label = str(item.get("displayLabel") or item.get("label") or "")
        normalized = re.sub(r"\s+", "", label)
        return any(token in normalized for token in ["工作内容", "工作职责", "职责描述", "实习内容", "工作描述", "描述", "内容"])

    def platform_preflight(self, job_url):
        """Check known-platform stable facts before opening or reconnecting a page."""
        if not HotjobAdapter.matches_url(job_url):
            self.preflight_resume_gaps = []
            return []
        resume = load_resume(self.resume_path)
        host = urllib.parse.urlparse(job_url).hostname or ""
        rules_path = RULES_DIR / f"{host}.json"
        try:
            rules = json.loads(rules_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            rules = {}
        templates = (
            (rules.get("platform") or {}).get("preflightPaths")
            or [
                "basic.health_status",
                "emergency_contact.name",
                "emergency_contact.phone",
            ]
        )
        paths = []
        for template in templates:
            if ".*." not in template:
                paths.append(template)
                continue
            collection, suffix = template.split(".*.", 1)
            for index, _ in enumerate(get_path(resume, collection) or []):
                paths.append(f"{collection}.{index}.{suffix}")
        gaps = [
            path
            for path in paths
            if not value_to_string(get_path(resume, path)).strip()
            or value_to_string(get_path(resume, path)).strip() == "待填写"
        ]
        self.preflight_resume_gaps = gaps
        if gaps:
            self.log(
                f"Hotjob 登录前简历库预检发现 {len(gaps)} 个稳定信息缺口；"
                "本轮不会猜测这些值，将在报告中列出路径。"
            )
        else:
            self.log("Hotjob 登录前简历库预检通过：健康、联系人、证明人和校内职务已有稳定记录。")
        return gaps

    def reject_unsafe_section_mappings(self, plan):
        rejected = 0
        strict_collection_sections = {
            "internships.": {"internships", "work"},
            "projects.": {"projects"},
            "awards.": {"awards"},
            "campus_experiences.": {"campus"},
            "family_members.": {"family"},
        }
        for item in plan:
            if item.get("action") != "fill" or not item.get("path"):
                continue
            section = item.get("section") or ""
            prefixes = SECTION_PATH_PREFIXES.get(section)
            if section == "work" and self._internships_fallback_to_work() and item["path"].startswith("internships."):
                continue
            strict_mismatch = any(
                item["path"].startswith(prefix)
                and section not in allowed_sections
                for prefix, allowed_sections in strict_collection_sections.items()
            )
            if not strict_mismatch and (not prefixes or item["path"].startswith(prefixes)):
                continue
            item["action"] = "review"
            item["reason"] = (
                f"planner defect：{section} section 不允许写入 {item['path']}，"
                "已降级为人工确认"
            )
            rejected += 1
        return rejected

    def reject_inconsistent_repeated_mappings(self, plan):
        """Prevent a repeated card from consuming another card's source path."""
        rejected = 0
        seen_paths = {}
        repeated_sections = {"education", "internships", "work", "projects", "awards", "campus", "family"}
        collection_for_section = {
            "education": "education",
            "internships": "internships",
            "projects": "projects",
            "awards": "awards",
            "campus": "campus_experiences",
            "family": "family_members",
        }

        def expected_attributes(section, label):
            text = re.sub(r"\s+", "", str(label or "")).lower()
            rules = {
                "education": [
                    (["学校"], {"school"}),
                    (["专业"], {"major"}),
                    (["成绩(gpa)", "gpa", "绩点"], {"gpa"}),
                    (["学习形式", "培养方式", "培养类型"], {"training_type"}),
                    (["学历类型"], {"education_type"}),
                    (["学历"], {"education_level"}),
                    (["学位"], {"degree"}),
                    (["开始时间", "开始日期", "入学时间"], {"start_date"}),
                    (["结束时间", "结束日期", "毕业时间"], {"end_date"}),
                ],
                "internships": [
                    (["单位名称", "公司名称", "实习公司", "实习单位"], {"company"}),
                    (["职位名称", "岗位名称", "实习岗位", "实习职位"], {"title"}),
                    (["实习内容", "工作内容", "工作职责", "职责描述", "工作描述"], {"description"}),
                    (["开始时间", "开始日期"], {"start_date"}),
                    (["结束时间", "结束日期"], {"end_date"}),
                ],
                "projects": [
                    (["项目名称"], {"name"}),
                    (["项目描述", "项目内容", "项目成果"], {"description"}),
                    (["项目角色", "担任角色", "职务"], {"role"}),
                    (["项目链接", "项目地址", "项目网址"], {"link"}),
                ],
                "awards": [
                    (["获奖描述", "奖项描述", "奖励描述"], {"description"}),
                    (["获奖时间", "奖励时间"], {"date"}),
                    (["获奖级别", "奖项级别", "奖励级别"], {"level"}),
                    (["获奖项", "奖项名称", "获奖名称", "奖励名称"], {"name"}),
                ],
                "campus": [
                    (["组织/团体名称", "组织名称", "团体名称"], {"organization"}),
                    (["担任职务", "职务", "职位名称"], {"title"}),
                    (["职责和成就", "职责", "成就", "描述", "内容"], {"description"}),
                    (["开始时间", "开始日期"], {"start_date"}),
                    (["结束时间", "结束日期"], {"end_date"}),
                ],
            }
            for tokens, attrs in rules.get(section, []):
                if any(re.sub(r"\s+", "", token).lower() in text for token in tokens):
                    return attrs
            return set()
        for item in plan:
            if item.get("action") != "fill" or not item.get("path"):
                continue
            section = item.get("section") or ""
            if section not in repeated_sections:
                continue
            path = item.get("path") or ""
            match = re.fullmatch(r"([a-z_]+)\.(\d+)\.([a-z_]+)", path)
            if not match:
                # Portfolio fallback fields intentionally live in the last
                # project card while retaining portfolio.* source paths.
                continue
            collection, source_index, attribute = match.groups()
            expected_collection = collection_for_section.get(section)
            if section == "work" and self._internships_fallback_to_work():
                expected_collection = "internships"
            card_index = item.get("cardIndex")
            defect = ""
            if expected_collection and collection != expected_collection:
                defect = f"{section} 卡片不允许使用 {path}"
            elif expected_attributes(section, item.get("displayLabel") or item.get("label")) and attribute not in expected_attributes(
                section, item.get("displayLabel") or item.get("label")
            ):
                defect = (
                    f"字段“{item.get('displayLabel') or item.get('label')}”"
                    f"不允许使用 {path}"
                )
            elif card_index is not None and int(card_index) != int(source_index):
                defect = (
                    f"页面第 {int(card_index) + 1} 张卡片错误映射到 {path}；"
                    "记录索引不一致"
                )
            elif path in seen_paths:
                previous_transform = seen_paths[path].get("valueTransform") or ""
                current_transform = item.get("valueTransform") or ""
                if not (
                    previous_transform
                    and current_transform
                    and previous_transform != current_transform
                ):
                    defect = f"来源路径 {path} 已被另一控件使用"
            if defect:
                item["action"] = "review"
                item["reason"] = f"planner defect：{defect}，已阻止自动填写"
                rejected += 1
                continue
            seen_paths[path] = item
        return rejected

    def reject_semantic_label_mappings(self, plan, values=None):
        """Block selected values, placeholders, and questions masquerading as labels."""
        values = values or self.resume_values()
        paths_by_value = {}
        for path, value in values.items():
            normalized_value = re.sub(r"\s+", "", str(value or "")).lower()
            if normalized_value:
                paths_by_value.setdefault(normalized_value, set()).add(path)
        rejected = 0
        for item in plan or []:
            if item.get("action") != "fill" or not item.get("path"):
                continue
            label = str(item.get("displayLabel") or item.get("primaryLabel") or item.get("label") or "")
            compact = re.sub(r"\s+", "", label).replace("：", "").replace(":", "").lower()
            path = str(item.get("path") or "")
            defect = ""
            if compact in {"必填项未填写", "未填写", "请选择", "请输入", "未识别字段"}:
                defect = f"“{label}”是占位/状态文本，不是稳定字段名"
            elif compact in paths_by_value and path not in paths_by_value[compact]:
                actual_sources = "、".join(sorted(paths_by_value[compact])[:3])
                defect = f"“{label}”看起来是当前值（来源 {actual_sources}），不是 {path} 的字段名"
            elif "外语水平" in compact and not (
                path == "language_summary" or path.startswith("languages.")
            ):
                defect = f"外语水平不允许映射到 {path}"
            elif any(token in compact for token in ["服从公司分配", "是否接受调剂", "是否接收工作地点调剂"]):
                if not path.startswith("preferences.accept_"):
                    defect = f"服从/调剂问题不允许映射到 {path}"
            elif any(token in compact for token in ["招聘信息来源", "信息获取渠道", "招聘信息获取渠道"]):
                if path != "preferences.source":
                    defect = f"招聘来源问题不允许映射到 {path}"
            if not defect:
                continue
            item["action"] = "review"
            item["reason"] = f"planner defect：{defect}，已阻止自动填写"
            rejected += 1
        return rejected

    def promote_confirmed_fields(self, plan, values):
        promoted = 0
        current_end_indexes = set()
        for item in plan:
            path = item.get("path") or ""
            if not path:
                continue
            value = self._normalized_value(path, values, item.get("valueTransform") or "")
            item["value"] = value
            is_exp_date = self.fill_experience_dates and (
                path.startswith("education.") or path.startswith("internships.")
            ) and (path.endswith(".start_date") or path.endswith(".end_date")) and value and value != "至今"
            is_education_level = self.fill_education_levels and path.startswith("education.") and path.endswith(".education_level")
            is_explicit_path = path in self.fill_review_paths
            if is_exp_date or is_education_level or is_explicit_path:
                item["action"] = "fill"
                item["reason"] = "本次用户明确要求填写"
                promoted += 1
            if self.fill_experience_dates and path.startswith("internships.") and path.endswith(".end_date") and value == "至今":
                try:
                    current_end_indexes.add(int(path.split(".")[1]))
                except (IndexError, ValueError):
                    pass
        if self.fill_experience_dates and current_end_indexes:
            for item in plan:
                label = item.get("displayLabel") or item.get("label") or ""
                signature = item.get("signature") or ""
                if label != "至今" or "|至今|checkbox|" not in signature:
                    continue
                if item.get("section") != "internships" and not (
                    item.get("section") == "work" and self._internships_fallback_to_work()
                ):
                    continue
                try:
                    if item.get("cardIndex") is not None and item.get("section") == "work":
                        index = int(item.get("cardIndex") or 0)
                    else:
                        index = int(signature.rsplit("|", 1)[-1])
                except (TypeError, ValueError):
                    continue
                if index not in current_end_indexes:
                    continue
                item["action"] = "fill"
                item["path"] = f"internships.{index}.end_date"
                item["value"] = "是"
                item["reason"] = "本次用户明确要求填写经历时间，简历该段结束时间为至今"
                promoted += 1
        return promoted

    def _internships_fallback_to_work(self):
        """Keep Runner compatible with lightweight test/dry-run agents."""
        method = getattr(self.agent, "internships_fallback_to_work", None)
        return bool(method()) if callable(method) else False

    def scan(self, write_report=True):
        result = self.agent.scan_plan(self.resume_path)
        self.plan = self.apply_rules(result["plan"])
        result["plan"] = self.plan
        if write_report:
            self.write_report(result)
        return result

    def fill(self, write_report=True):
        result = self.agent.fill_plan(self.plan)
        self.last_fill_result = result
        if write_report:
            self.write_report({"plan": self.plan, "fillResult": result})
        return result

    def diagnose_sections(self, counts):
        self.section_diagnostics = self.agent.section_diagnostics(counts)
        if self.portfolio_project_fallback:
            for item in self.section_diagnostics:
                if item.get("key") == "projects":
                    note = "作品集将使用最后一张项目经历卡承载"
                    item["note"] = "；".join(part for part in [item.get("note"), note] if part)
                elif item.get("key") == "portfolio":
                    item["note"] = "页面无独立作品 section，已转为项目经历 fallback"
        self.log("段数诊断：")
        for item in self.section_diagnostics:
            note = f"；{item['note']}" if item.get("note") else ""
            label = item.get("matchedLabel") or "未识别"
            self.log(
                f"- {item['title']}：简历目标 {item['target']} 段，"
                f"页面已有 {item['current']} 段，需新增 {item['needed']} 段"
                f"（匹配 section：{label}）{note}"
            )
        return self.section_diagnostics

    def write_report(self, data):
        self.report_dir.mkdir(parents=True, exist_ok=True)
        key = self.rule_key()
        json_path = self.report_dir / f"{key}-latest-plan.json"
        md_path = self.report_dir / f"{key}-latest-report.md"
        if self.expanded_sections and "expandedSections" not in data:
            data["expandedSections"] = self.expanded_sections
        if self.trimmed_sections and "trimmedSections" not in data:
            data["trimmedSections"] = self.trimmed_sections
        if self.section_diagnostics and "sectionDiagnostics" not in data:
            data["sectionDiagnostics"] = self.section_diagnostics
        expansion_failures = getattr(self.agent, "section_expansion_failures", [])
        if expansion_failures and "sectionExpansionFailures" not in data:
            data["sectionExpansionFailures"] = expansion_failures
        reconciliation_failures = getattr(self.agent, "section_reconciliation_failures", [])
        if reconciliation_failures and "sectionReconciliationFailures" not in data:
            data["sectionReconciliationFailures"] = reconciliation_failures
        if "missingResumeItems" not in data:
            data["missingResumeItems"] = self.missing_resume_items(data.get("plan") or self.plan or [])
        if self.preflight_resume_gaps and "preflightResumeGaps" not in data:
            data["preflightResumeGaps"] = self.preflight_resume_gaps
        if self.save_result and "saveResult" not in data:
            data["saveResult"] = self.save_result
        if self.final_audit_result and "finalAudit" not in data:
            data["finalAudit"] = self.final_audit_result
        if self.quality_gate_result and "qualityGate" not in data:
            data["qualityGate"] = self.quality_gate_result
        if self.repair_rounds and "repairRounds" not in data:
            data["repairRounds"] = self.repair_rounds
        if self.timing_clock and "timing" not in data:
            data["timing"] = self.timing_clock.snapshot(self.agent.browser_started_at)
        session_info = getattr(self.agent, "session_info", None)
        if "runtimeSession" not in data and callable(session_info):
            session = session_info()
            data["runtimeSession"] = {
                "sessionKey": session.get("sessionKey"),
                "sessionSource": session.get("sessionSource"),
                "profileDir": session.get("profileDir"),
            }
        json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        md_path.write_text(self.render_report(data), encoding="utf-8")
        self.report_written = True
        self.log(f"已写入报告：{md_path}")

    def _looks_like_resume_gap(self, item):
        label = item.get("displayLabel") or item.get("label") or ""
        reason = item.get("reason") or ""
        path = item.get("path") or ""
        value = item.get("value") or ""
        if path and not value:
            return True
        if "简历库没有值" in reason:
            return True
        if not label or label == "未识别字段":
            return False
        excluded_tokens = [
            "推荐", "内推", "验证码", "隐私", "协议", "附件", "作品", "论文",
            "提交", "没有工作经历", "同步更新", "其他意向",
        ]
        if any(token in label for token in excluded_tokens):
            return False
        stable_labels = {
            "年龄", "婚姻状况", "是否有驾驶证", "驾驶证", "学历类型",
            "国籍（地区）", "国籍", "所在地点", "当前所在城市", "期望工作地点",
            "意向城市", "意向工作地点",
        }
        if label in stable_labels:
            return True
        if "未匹配到简历字段" not in reason:
            return False
        return True

    def missing_resume_items(self, plan):
        items = []
        seen = set()
        resume = load_resume(self.resume_path)
        repeated_collections = {
            "education": "education",
            "internships": "internships",
            "work": "internships" if self._internships_fallback_to_work() else "work",
            "projects": "projects",
            "awards": "awards",
            "family": "family_members",
        }
        mapped_labels = {
            (
                item.get("section") or "",
                item.get("displayLabel") or item.get("label") or "",
            )
            for item in plan
            if item.get("path")
        }
        for item in plan:
            if item.get("action") == "fill":
                continue
            if "planner defect" in (item.get("reason") or ""):
                continue
            section = item.get("section") or ""
            label = item.get("displayLabel") or item.get("label") or ""
            collection = repeated_collections.get(section)
            card_index = item.get("cardIndex")
            if collection and card_index is not None:
                records = get_path(resume, collection) or []
                if int(card_index) >= len(records):
                    # This is an excess page card, not a missing resume fact.
                    continue
            if not item.get("path") and (section, label) in mapped_labels:
                # Another card with the same semantic label already mapped;
                # treat this as a scanner/cardinality issue rather than asking
                # the user to add a fact that is already represented.
                continue
            if not self._looks_like_resume_gap(item):
                continue
            label = label or "未识别字段"
            path = item.get("path") or ""
            reason = item.get("reason") or "需补充"
            key = (label, path, reason)
            if key in seen:
                continue
            seen.add(key)
            if path:
                if item.get("value"):
                    detail = f"{label}：页面需要独立字段；简历库已有 `{path}`，但仍需确认/派生后填写。"
                else:
                    detail = f"{label}：`{path}` 当前为空，需补充稳定值或本次手动填写。"
            else:
                detail = f"{label}：简历库暂无对应路径；如这是稳定事实，应补充到 `resume.yaml`。"
            items.append({"label": label, "path": path, "reason": reason, "detail": detail})
        return items

    def render_report(self, data):
        plan = data.get("plan") or self.plan or []
        fill_result = data.get("fillResult") or {}
        save_result = data.get("saveResult") or self.save_result or {}
        audit = data.get("finalAudit") or self.final_audit_result or {}
        quality_gate = data.get("qualityGate") or self.quality_gate_result or {}
        repair_rounds = data.get("repairRounds") or self.repair_rounds or []
        fillable = [item for item in plan if item.get("action") == "fill"]
        review = [item for item in plan if item.get("action") == "review"]
        skipped = [item for item in plan if item.get("action") == "skip"]
        missing = self.missing_resume_items(plan)
        lines = [
            "# 网申填写报告",
            "",
            f"- 页面规则：`{self.rule_key()}`",
            f"- 简历来源：`{self.resume_path}`",
            f"- 计划可自动填写：{len(fillable)}",
            f"- 需确认：{len(review)}",
            f"- 默认跳过：{len(skipped)}",
        ]
        timing = data.get("timing") or {}
        if timing:
            lines.extend([
                f"- 主动自动化耗时：{timing.get('activeAutomationSeconds', 0)} 秒",
                f"- 人工等待耗时：{timing.get('manualWaitSeconds', 0)} 秒",
                f"- 故障恢复耗时：{timing.get('recoverySeconds', 0)} 秒",
                f"- 浏览器驻留时间：{timing.get('browserResidencySeconds', 0)} 秒",
                f"- 总墙钟时间：{timing.get('wallClockSeconds', 0)} 秒",
            ])
        expanded_sections = data.get("expandedSections") or []
        if expanded_sections:
            expanded_text = "；".join(f"{item.get('section')} +{item.get('added')}" for item in expanded_sections)
            lines.append(f"- 本次新增并验证模块：{expanded_text}")
        else:
            lines.append("- 本次新增模块：无")
        trimmed_sections = data.get("trimmedSections") or []
        if trimmed_sections:
            trimmed_text = "；".join(
                f"{item.get('section')} -{item.get('removed')}"
                for item in trimmed_sections
            )
            lines.append(f"- 本次清理并验证多余模块：{trimmed_text}")
        expansion_failures = data.get("sectionExpansionFailures") or []
        reconciliation_failures = data.get("sectionReconciliationFailures") or []
        lines.append(f"- 本次扩段失败/未验证：{len(expansion_failures)}")
        lines.append(f"- 本次多余段清理失败/需确认：{len(reconciliation_failures)}")
        if fill_result:
            lines.append(f"- 本次实际填写：{fill_result.get('filled', 0)}")
            lines.append(f"- 本次失败/需人工：{len(fill_result.get('failed') or [])}")
        if save_result:
            if save_result.get("saved") is True:
                lines.append("- 页面保存：已执行一次显式保存并观察到本次保存成功")
            elif save_result.get("attempted"):
                lines.append(f"- 页面保存：未验证；{save_result.get('reason', '未知原因')}")
            else:
                lines.append(f"- 页面保存：未执行；{save_result.get('reason', '平台未提供统一保存')}")
        if audit:
            audit_phase = "保存后" if save_result.get("saved") is True else "写后"
            lines.append(f"- {audit_phase}可见值匹配：{len(audit.get('correctlyFilled') or [])}")
            lines.append(f"- {audit_phase}值不一致：{len(audit.get('mismatched') or [])}")
            lines.append(f"- {audit_phase}无法复核：{len(audit.get('unverified') or [])}")
        if quality_gate:
            gate_passed = quality_gate.get("passed") is True
            lines.append(f"- 自动填写质量门：{'通过，可进入人工复核' if gate_passed else '未通过，仍需修复/确认'}")
            lines.append(
                f"- 已验证覆盖率：{quality_gate.get('verified', 0)}/"
                f"{quality_gate.get('planned', 0)}（{quality_gate.get('coveragePercent', 0)}%）"
            )
            lines.append(f"- 定向修复轮数：{len(repair_rounds)}")
        if quality_gate and quality_gate.get("blockingReasons"):
            lines.extend(["", "## 质量门阻塞项"])
            for reason in quality_gate.get("blockingReasons")[:40]:
                lines.append(f"- {reason}")
        section_diagnostics = data.get("sectionDiagnostics") or self.section_diagnostics or []
        lines.extend(["", "## 段数诊断"])
        if section_diagnostics:
            for item in section_diagnostics:
                label = item.get("matchedLabel") or "未识别"
                note = f"；{item.get('note')}" if item.get("note") else ""
                lines.append(
                    f"- {item.get('title')}：简历目标 {item.get('target')} 段，"
                    f"页面已有 {item.get('current')} 段，需新增 {item.get('needed')} 段"
                    f"（匹配 section：{label}）{note}"
                )
        else:
            lines.append("- 本次未生成段数诊断。")
        if expansion_failures:
            lines.extend(["", "## 扩段失败/未验证"])
            for item in expansion_failures[:20]:
                lines.append(f"- {item.get('section')}：{item.get('reason')}")
        if reconciliation_failures:
            lines.extend(["", "## 多余段清理失败/需确认"])
            for item in reconciliation_failures[:20]:
                lines.append(f"- {item.get('section')}：{item.get('reason')}")
        lines.extend(["", "## 正确填写"])
        correctly_filled = audit.get("correctlyFilled") or []
        if correctly_filled:
            for item in correctly_filled[:120]:
                lines.append(f"- {item.get('label')} <- `{item.get('path')}`")
        elif fill_result:
            lines.append("- 本轮有填写动作，但没有写后可见值证据，不能标记为正确填写。")
        else:
            lines.append("- 本轮未执行填写。")
        technical_items = list(audit.get("mismatched") or []) + list(audit.get("unverified") or [])
        lines.extend(["", "## 技术失败 / 未验证"])
        if technical_items or fill_result.get("failed"):
            combined = list(fill_result.get("failed") or []) + technical_items
            seen_failures = set()
            unique_failures = []
            for item in combined:
                key = (
                    item.get("locatorKey") or "",
                    item.get("path") or "",
                    item.get("label") or item.get("id") or "",
                    item.get("reason") or "",
                )
                if key in seen_failures:
                    continue
                seen_failures.add(key)
                unique_failures.append(item)
            for item in unique_failures[:120]:
                lines.append(
                    f"- {item.get('label') or item.get('path') or item.get('id')}："
                    f"{item.get('reason') or '写后未验证'}"
                )
        else:
            lines.append("- 暂未发现技术失败或未验证动作。")
        lines.extend(["", "## 计划自动填写（非成功证明）"])
        for item in fillable[:80]:
            lines.append(f"- {item.get('displayLabel') or item.get('label')} <- `{item.get('path')}`")
        lines.extend(["", "## 目前简历库缺少/需补充的信息"])
        preflight_gaps = data.get("preflightResumeGaps") or self.preflight_resume_gaps or []
        if preflight_gaps:
            for path in preflight_gaps:
                lines.append(f"- `{path}`：Hotjob 登录前稳定信息预检为空。")
        if missing:
            for item in missing[:80]:
                lines.append(f"- {item['detail']}")
        if not preflight_gaps and not missing:
            lines.append("- 暂未发现明确缺失的简历库字段。")
        lines.extend(["", "## 需确认"])
        for item in review[:120]:
            label = item.get("displayLabel") or item.get("label")
            reason = item.get("reason") or "需人工确认"
            lines.append(f"- {label}：{reason}")
        lines.extend(["", "## 默认跳过"])
        for item in skipped[:80]:
            label = item.get("displayLabel") or item.get("label")
            reason = item.get("reason") or "默认跳过"
            lines.append(f"- {label}：{reason}")
        if audit:
            lines.extend(["", "## 最终只读审计"])
            lines.append(f"- 页面：{audit.get('title') or '未获取'}")
            lines.append(f"- URL：`{audit.get('url') or '未获取'}`")
            lines.append(f"- 页面附件记录数：{audit.get('attachmentCount', 0)}")
            required_empty = audit.get("requiredEmpty")
            if audit.get("auditAvailable") is False or required_empty is None:
                lines.append("- 可见必填空项：未验证")
            else:
                lines.append(
                    f"- 可见必填空项：{('；'.join(required_empty[:40]) if required_empty else '未发现')}"
                )
            privacy = audit.get("privacyChecked")
            lines.append(
                "- 隐私/声明状态："
                + ("已勾选" if privacy is True else ("未勾选" if privacy is False else "未验证"))
            )
            submit_visible = audit.get("finalSubmitVisible")
            lines.append(
                "- 最终提交按钮："
                + ("仍可见" if submit_visible is True else ("未发现" if submit_visible is False else "未验证"))
            )
        lines.extend(["", "我没有点击最终提交。", ""])
        return "\n".join(lines)

    def _target_section_counts(
        self,
        education_count=None,
        internship_count=None,
        work_count=None,
        project_count=None,
        include_optional_sections=False,
    ):
        resume = load_resume(self.resume_path)
        target_education = int(education_count) if education_count is not None else max(1, len(resume.get("education") or []))
        if internship_count is not None:
            target_internship = int(internship_count)
            target_work = int(work_count or 0)
        else:
            target_internship = int(work_count) if work_count is not None else len(resume.get("internships") or [])
            target_work = 0
        # Resume-backed modules are now default targets whenever the page has
        # the corresponding section.  Keep the old flag in the API for
        # compatibility with callers and saved commands, but do not let its
        # absence silently suppress stable project/application content.
        target_project = int(project_count) if project_count is not None else len(resume.get("projects") or [])
        target_awards = len(resume.get("awards") or [])
        target_campus = len(resume.get("campus_experiences") or [])
        language_values = resume.get("languages") or {}
        target_languages = int(bool(
            include_optional_sections
            and (value_to_string(resume.get("language_summary"))
            or any(value_to_string(value) for value in language_values.values())
            )
        ))
        self_evaluation_path = resume.get("self_evaluation_default") or "product_self_evaluation"
        target_self_evaluation = int(bool(
            value_to_string(resume.get(self_evaluation_path))
        ))
        portfolio_link = (
            value_to_string((resume.get("portfolio") or {}).get("link"))
            or value_to_string((resume.get("links") or {}).get("portfolio"))
        )
        target_portfolio = int(bool(portfolio_link))
        return {
            "education": max(1, target_education),
            "internships": max(0, target_internship),
            "work": max(0, target_work),
            "projects": max(0, target_project),
            "awards": max(0, target_awards),
            "campus": max(0, target_campus),
            "languages": max(0, target_languages),
            "self_evaluation": max(0, target_self_evaluation),
            "portfolio": max(0, target_portfolio),
        }

    def _adjust_portfolio_target_for_page(self, counts):
        """Represent a portfolio as one extra project card when required."""
        adjusted = dict(counts or {})
        has_section = getattr(self.agent, "_has_section", None)
        has_portfolio_section = bool(callable(has_section) and (
            has_section("作品") or has_section("作品集")
        ))
        has_project_section = bool(callable(has_section) and (
            has_section("项目经历") or has_section("项目经验")
        ))
        self.portfolio_project_fallback = bool(
            adjusted.get("portfolio", 0)
            and not has_portfolio_section
            and has_project_section
        )
        if self.portfolio_project_fallback:
            adjusted["projects"] = int(adjusted.get("projects", 0) or 0) + 1
            adjusted["portfolio"] = 0
        return adjusted

    def _run_read_only_audit(self, counts):
        audit_method = getattr(self.agent, "final_audit", None)
        if not callable(audit_method):
            return {
                "correctlyFilled": [],
                "mismatched": [],
                "unverified": [{
                    "label": "最终审计",
                    "path": "",
                    "reason": "当前控制器不支持写后只读审计",
                }],
                "requiredEmpty": None,
                "privacyChecked": None,
                "finalSubmitVisible": None,
                "attachmentCount": 0,
                "finalSubmissionClicked": False,
                "auditAvailable": False,
            }
        try:
            return audit_method(self.plan, counts)
        except Exception as error:
            self.log(f"只读审计异常：{error}")
            return {
                "correctlyFilled": [],
                "mismatched": [],
                "unverified": [{
                    "label": "最终审计",
                    "path": "",
                    "reason": f"只读审计异常：{error}",
                }],
                "requiredEmpty": None,
                "privacyChecked": None,
                "finalSubmitVisible": None,
                "attachmentCount": 0,
                "finalSubmissionClicked": False,
                "auditAvailable": False,
            }

    def evaluate_quality_gate(self, plan, audit, counts=None):
        """Return a deterministic completion verdict from live-page evidence."""
        planned = [
            item for item in plan or []
            if item.get("action") == "fill" and item.get("value")
        ]
        correctly_filled = list((audit or {}).get("correctlyFilled") or [])
        mismatched = list((audit or {}).get("mismatched") or [])
        unverified = list((audit or {}).get("unverified") or [])
        audit_available = (audit or {}).get("auditAvailable") is not False
        if not audit:
            audit_available = False
        verified = min(len(planned), len(correctly_filled))
        coverage = round((verified / len(planned) * 100) if planned else 100, 1)
        planner_defects = [
            item for item in plan or []
            if "planner defect" in str(item.get("reason") or "")
        ]
        required_reviews = [
            item for item in plan or []
            if item.get("action") == "review" and item.get("required")
        ]
        required_empty = (audit or {}).get("requiredEmpty")
        blocking_reasons = []
        correctness_reasons = []
        if not plan:
            correctness_reasons.append("页面未扫描到任何可规划字段，不能证明表单已完成")
        if planned and not audit_available:
            correctness_reasons.append(f"{len(planned)} 个计划字段缺少专用写后可见值审计")
        if mismatched:
            correctness_reasons.append(f"{len(mismatched)} 个字段写后值与简历来源不一致")
        if unverified:
            correctness_reasons.append(f"{len(unverified)} 个字段写后无法复核")
        if planned and verified < len(planned):
            correctness_reasons.append(f"计划填写 {len(planned)} 项，仅验证 {verified} 项")
        if planner_defects:
            correctness_reasons.append(f"发现 {len(planner_defects)} 个 planner defect，已阻止相关自动填写")
        blocking_reasons.extend(correctness_reasons)
        if required_empty:
            blocking_reasons.append(f"仍有 {len(required_empty)} 个可见必填项为空")
        if required_reviews:
            blocking_reasons.append(f"仍有 {len(required_reviews)} 个必填字段需要人工确认")

        section_blockers = []
        diagnostics = (audit or {}).get("sectionDiagnostics") or self.section_diagnostics or []
        strict_sections = {"education", "internships", "work", "projects", "awards", "campus"}
        for item in diagnostics:
            key = item.get("key")
            if key not in strict_sections:
                continue
            target = int(item.get("target", 0) or 0)
            current = int(item.get("current", 0) or 0)
            if (target > 0 and current != target) or (target == 0 and current > 0):
                section_blockers.append(
                    f"{item.get('title') or key}段数不一致：目标 {target}，页面 {current}"
                )
        blocking_reasons.extend(section_blockers)
        expansion_failures = list(getattr(self.agent, "section_expansion_failures", []) or [])
        reconciliation_failures = list(getattr(self.agent, "section_reconciliation_failures", []) or [])
        if expansion_failures:
            blocking_reasons.append(f"{len(expansion_failures)} 个重复模块扩段失败或未验证")
        if reconciliation_failures:
            blocking_reasons.append(f"{len(reconciliation_failures)} 个多余模块未能安全清理")
        if (audit or {}).get("finalSubmissionClicked") is True:
            correctness_reasons.append("检测到最终提交状态异常")
            blocking_reasons.append("检测到最终提交状态异常")

        blocking_reasons = list(dict.fromkeys(blocking_reasons))
        correctness_reasons = list(dict.fromkeys(correctness_reasons))
        correctness_passed = not correctness_reasons
        return {
            "status": "passed" if not blocking_reasons else "failed",
            "passed": not blocking_reasons,
            "correctnessPassed": correctness_passed,
            "planned": len(planned),
            "verified": verified,
            "coveragePercent": coverage,
            "mismatched": len(mismatched),
            "unverified": len(unverified),
            "requiredEmpty": len(required_empty or []),
            "requiredReview": len(required_reviews),
            "plannerDefects": len(planner_defects),
            "sectionBlockers": section_blockers,
            "blockingReasons": blocking_reasons,
        }

    def run(
        self,
        job_url,
        fill_confirmed=False,
        wait_user=True,
        # Kept for CLI/API compatibility. Attachments are never a gate now.
        require_attachment_ready=True,
        attachment_ready=False,
        clear_parsed_after_attachment=False,
        clear_internship_descriptions=False,
        education_count=None,
        internship_count=None,
        work_count=None,
        project_count=None,
        include_optional_sections=False,
    ):
        self.platform_preflight(job_url)
        state = self.agent.open_job(job_url)
        print_state("OPEN_RESULT", state)
        if state.get("status") == "need_login":
            print(
                "NEED_USER_ACTION: 请在当前受控 Chrome 完成登录/验证，然后重新运行同一命令。"
                "浏览器会继续保留，CLI 现在直接退出，不等待回车。",
                flush=True,
            )
            return "need_login"
        if not self.agent._looks_like_application(state):
            self.log("当前还没有确认进入申请表，停止在安全边界。")
            return state.get("status") or "not_application"
        # `require_attachment_ready` and `attachment_ready` are retained so old
        # callers do not break, but neither can pause the workflow or request an
        # upload. Existing attachments are read-only context only.
        _ = require_attachment_ready
        if fill_confirmed and attachment_ready:
            self.log("已忽略附件就绪标记：本流程不上传、不要求上传附件，继续扫描并填写可用字段。")
        if fill_confirmed and clear_parsed_after_attachment:
            self.log("按显式参数清理网页自动解析字段；附件区域保持不变，再从 resume.yaml 填写。")
            self.agent.clear_form()
        if fill_confirmed and clear_internship_descriptions:
            self.agent.clear_internship_descriptions()
        counts = self._target_section_counts(
            education_count=education_count,
            internship_count=internship_count,
            work_count=work_count,
            project_count=project_count,
            include_optional_sections=include_optional_sections,
        )
        counts = self._adjust_portfolio_target_for_page(counts)
        if self.portfolio_project_fallback:
            self.log("页面没有独立作品 section：已把作品集转换为最后一张项目经历卡。")
        self.log(
            "目标重复模块段数："
            f"教育 {counts['education']}，"
            f"实习 {counts['internships']}，"
            f"工作 {counts['work']}，"
            f"项目 {counts['projects']}，"
            f"获奖 {counts['awards']}，"
            f"语言 {counts['languages']}，"
            f"自我评价 {counts['self_evaluation']}，"
            f"作品 {counts['portfolio']}。"
        )
        self.diagnose_sections(counts)
        reconcile_method = getattr(self.agent, "reconcile_excess_sections", None)
        if callable(reconcile_method):
            self.trimmed_sections = reconcile_method(counts)
        expansion_counts = dict(counts)
        if self._internships_fallback_to_work() and counts.get("internships", 0):
            expansion_counts["work"] = max(
                int(expansion_counts.get("work", 0) or 0),
                int(expansion_counts.get("internships", 0) or 0),
            )
            expansion_counts["internships"] = 0
            self.log("页面没有实习经历 section：将把实习目标段数转交给工作经历模块。")
        self.expanded_sections = self.agent.expand_sections(
            education_count=expansion_counts["education"],
            internship_count=expansion_counts["internships"],
            work_count=expansion_counts["work"],
            project_count=expansion_counts["projects"],
            award_count=expansion_counts["awards"],
            campus_count=expansion_counts["campus"],
            language_count=expansion_counts["languages"],
            self_evaluation_count=expansion_counts["self_evaluation"],
            portfolio_count=expansion_counts["portfolio"],
        )
        self.scan(write_report=False)
        if fill_confirmed:
            fill_result = self.fill(write_report=False)
            self.final_audit_result = self._run_read_only_audit(counts)
            previous_failures = len(self.final_audit_result.get("mismatched") or []) + len(
                self.final_audit_result.get("unverified") or []
            )
            repair_method = getattr(self.agent, "repair_failed_fields", None)
            for round_number in range(1, 3):
                if not previous_failures or self.final_audit_result.get("auditAvailable") is False:
                    break
                if not callable(repair_method):
                    break
                repair_result = repair_method(self.plan, self.final_audit_result)
                attempted = int((repair_result or {}).get("attempted", 0) or 0)
                if not attempted:
                    break
                next_audit = self._run_read_only_audit(counts)
                next_failures = len(next_audit.get("mismatched") or []) + len(
                    next_audit.get("unverified") or []
                )
                progress = next_failures < previous_failures
                self.repair_rounds.append({
                    "round": round_number,
                    "attempted": attempted,
                    "beforeFailures": previous_failures,
                    "afterFailures": next_failures,
                    "progress": progress,
                })
                self.final_audit_result = next_audit
                if not progress:
                    self.log("定向修复后失败数没有下降，停止重复尝试并保留明确阻塞项。")
                    break
                previous_failures = next_failures

            pre_save_gate = self.evaluate_quality_gate(self.plan, self.final_audit_result, counts)
            save_method = getattr(self.agent, "save_form", None)
            if pre_save_gate.get("correctnessPassed") and callable(save_method):
                try:
                    self.save_result = save_method()
                except Exception as error:
                    self.save_result = {
                        "attempted": True,
                        "saved": False,
                        "reason": f"保存适配器异常：{error}",
                    }
                    self.log(self.save_result["reason"])
            elif not pre_save_gate.get("correctnessPassed"):
                self.save_result = {
                    "attempted": False,
                    "saved": None,
                    "reason": "写后正确性门未通过，为避免保存已知错误或未验证值，本轮不保存",
                }
            else:
                self.save_result = {
                    "attempted": False,
                    "saved": None,
                    "reason": "当前控制器不支持统一保存",
                }
            if self.save_result.get("attempted"):
                self.final_audit_result = self._run_read_only_audit(counts)
            if self.final_audit_result.get("auditAvailable") is not False:
                self.last_fill_result = {
                    "filled": len(self.final_audit_result.get("correctlyFilled") or []),
                    "failed": list(self.final_audit_result.get("mismatched") or [])
                    + list(self.final_audit_result.get("unverified") or []),
                    "verification": self.final_audit_result,
                }
            self.quality_gate_result = self.evaluate_quality_gate(
                self.plan, self.final_audit_result, counts
            )
        else:
            self.log("已生成填写计划；未收到明确确认，不执行自动填写。")
            self.final_audit_result = self._run_read_only_audit(counts)
        final_sections = self.final_audit_result.get("sectionDiagnostics") or []
        if final_sections:
            self.section_diagnostics = final_sections
        self.write_report({
            "plan": self.plan,
            "fillResult": self.last_fill_result,
            "saveResult": self.save_result,
            "finalAudit": self.final_audit_result,
            "qualityGate": self.quality_gate_result,
            "repairRounds": self.repair_rounds,
        })
        if fill_confirmed and not self.quality_gate_result.get("passed"):
            return "needs_attention"
        return "ready"

    def close(self):
        return self.agent.close()

    def detach(self):
        self.agent.detach()


def print_state(label, state):
    compact = {
        "status": state.get("status"),
        "url": state.get("url"),
        "title": state.get("title"),
        "controlCount": state.get("controlCount"),
        "fileCount": state.get("fileCount"),
    }
    print(f"{label}: {json.dumps(compact, ensure_ascii=False)}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Run campus application workflow from the Codex conversation.")
    parser.add_argument("job_url", nargs="?", help="Job detail or application URL")
    parser.add_argument(
        "--session-id",
        help="Browser isolation key. Defaults to CAA_SESSION_ID, then CODEX_THREAD_ID.",
    )
    parser.add_argument("--resume", default=default_resume_path(), help="resume.yaml path")
    parser.add_argument("--fill-confirmed", action="store_true", help="Fill fields after scanning. Use only after explicit confirmation.")
    parser.add_argument("--no-wait-user", action="store_true", help="Deprecated compatibility flag; checkpoints are always non-blocking.")
    parser.add_argument("--attachment-ready", action="store_true", help="Deprecated compatibility flag; attachments are never a workflow gate.")
    parser.add_argument("--no-attachment-required", action="store_true", help="Deprecated compatibility flag; attachments are always skipped.")
    parser.add_argument("--clear-parsed", action="store_true", help="Explicitly clear parser-filled form fields. Default preserves matching values.")
    parser.add_argument(
        "--clear-internship-descriptions",
        action="store_true",
        help="Clear only existing internship-description fields before refilling them from resume.yaml.",
    )
    parser.add_argument("--no-clear-parsed", action="store_true", help="Deprecated compatibility flag; parser-filled values are preserved by default.")
    parser.add_argument("--keep-open", action="store_true", help="Deprecated compatibility flag; the reconnectable Chrome session persists without blocking the CLI.")
    parser.add_argument("--no-keep-open-on-failure", action="store_true", help="Legacy flag; ignored unless --close-on-finish is also used.")
    parser.add_argument("--close-on-finish", action="store_true", help="Explicitly close only the current dedicated Chrome profile at the end.")
    parser.add_argument("--hold-seconds", type=int, default=0, help="Deprecated compatibility flag; the CLI no longer sleeps to keep Chrome alive.")
    parser.add_argument("--keep-other-controlled-browsers", action="store_true", help="Deprecated compatibility flag; other controlled profiles are never closed by default.")
    parser.add_argument("--fresh-browser", action="store_true", help="Restart only the current dedicated Chrome profile before opening the job URL.")
    parser.add_argument("--session-status", action="store_true", help="Print the reconnectable browser session state without opening or changing a page.")
    parser.add_argument("--close-session", action="store_true", help="Close only the current dedicated Chrome profile and exit.")
    parser.add_argument("--deep-debug", action="store_true", help="Allow slower re-scans and second-pass widget retries. Default is one-pass filling.")
    parser.add_argument("--education-count", type=int, default=None, help="Target number of education sections. Default: count from resume.yaml.")
    parser.add_argument("--internship-count", type=int, default=None, help="Target number of internship sections. Default: count from resume.yaml.")
    parser.add_argument("--work-count", type=int, default=None, help="Backward-compatible alias for internship sections unless --internship-count is set.")
    parser.add_argument("--project-count", type=int, default=None, help="Target number of project sections to add. Default: 0 unless --include-optional-sections is used.")
    parser.add_argument(
        "--include-optional-sections",
        action="store_true",
        help="Add the language module when requested; project, award, self-evaluation, and portfolio/works modules are now default targets when present.",
    )
    parser.add_argument("--fill-review-path", action="append", default=[], help="Promote a reviewed path to fill after explicit user confirmation.")
    parser.add_argument("--fill-experience-dates", action="store_true", help="Fill education/work start and end dates after explicit user confirmation.")
    parser.add_argument("--fill-education-levels", action="store_true", help="Fill education level fields after explicit user confirmation.")
    args = parser.parse_args()

    runner = Runner(
        args.resume,
        fill_review_paths=args.fill_review_path,
        fill_experience_dates=args.fill_experience_dates,
        fill_education_levels=args.fill_education_levels,
        one_pass=not args.deep_debug,
        session_id=args.session_id,
    )
    if runner.agent.session_source == "fallback":
        parser.error(
            "No browser isolation key is available. Run from a Codex conversation "
            "or pass --session-id / set CAA_SESSION_ID."
        )
    print(
        "SESSION_SCOPE: "
        + json.dumps(
            {
                "sessionKey": runner.agent.session_key,
                "source": runner.agent.session_source,
                "profileDir": str(runner.agent.profile_dir),
                "reportDir": str(runner.report_dir),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    if args.close_session:
        closed = runner.close()
        print(f"SESSION_CLOSED: {json.dumps({'closedProcesses': closed}, ensure_ascii=False)}", flush=True)
        return
    if args.session_status:
        print(f"SESSION_STATUS: {json.dumps(runner.agent.session_info(), ensure_ascii=False)}", flush=True)
        return
    if not args.job_url:
        parser.error("job_url is required unless --session-status or --close-session is used")
    if args.fresh_browser:
        closed = runner.close()
        print(f"FRESH_BROWSER: {json.dumps({'closedProcesses': closed}, ensure_ascii=False)}", flush=True)

    timing_clock = WorkflowClock(runner.agent.profile_dir, args.job_url)
    runner.timing_clock = timing_clock
    exit_code = 0
    status = ""
    try:
        status = runner.run(
            args.job_url,
            fill_confirmed=args.fill_confirmed,
            wait_user=not args.no_wait_user,
            require_attachment_ready=not args.no_attachment_required,
            attachment_ready=args.attachment_ready,
            clear_parsed_after_attachment=bool(args.clear_parsed and not args.no_clear_parsed),
            clear_internship_descriptions=args.clear_internship_descriptions,
            education_count=args.education_count,
            internship_count=args.internship_count,
            work_count=args.work_count,
            project_count=args.project_count,
            include_optional_sections=args.include_optional_sections,
        )
        timing_clock.add_recovery(runner.agent.recovery_seconds)
        if status == "need_login":
            timing_clock.checkpoint(status)
        else:
            timing_clock.finish("complete" if status == "ready" else "failed")
        if runner.plan and not runner.report_written:
            runner.write_report({"plan": runner.plan, "fillResult": runner.last_fill_result})
        print(f"RUN_STATUS: {json.dumps({'status': status, 'timing': timing_clock.snapshot(runner.agent.browser_started_at)}, ensure_ascii=False)}", flush=True)
        if status not in {"ready", "need_login"}:
            exit_code = 1
    except Exception as error:
        exit_code = 1
        runner.log(f"运行异常：{error}")
        timing_clock.add_recovery(runner.agent.recovery_seconds)
        timing_clock.finish("failed")
        if runner.agent.is_open():
            runner.log("受控 Chrome 会保留；后续命令可重新连接，CLI 不会阻塞等待。")
        else:
            runner.log("浏览器尚未成功打开，无法保留页面。")
    finally:
        if args.close_on_finish:
            runner.close()
        else:
            runner.detach()
            runner.log("CLI 已断开控制；专用 Chrome 继续保留，可由下一条命令通过 CDP 重连。")
    if exit_code:
        sys.exit(exit_code)


if __name__ == "__main__":
    main()

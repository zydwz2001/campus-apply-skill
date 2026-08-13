import re
import urllib.parse


HOTJOB_SECTION_TITLES = {
    "personal": ["个人基本信息", "基本信息"],
    "education": ["教育经历"],
    "preferences": ["求职意向"],
    "honors": ["实践荣誉"],
    "publications": ["科研成果"],
    "internships": ["实习经历"],
    "projects": ["项目经验", "项目经历"],
    "campus": ["其他实践活动"],
    "languages": ["外语能力"],
    "skills": ["计算机技能"],
    "hobbies": ["个人爱好"],
    "family": ["家庭关系"],
    "self_evaluation": ["自我评价"],
}

HOTJOB_SECTION_ALIASES = {
    "教育背景": "education",
    "教育经历": "education",
    "实习经历": "internships",
    "实习经验": "internships",
    "项目经历": "projects",
    "项目经验": "projects",
    "家庭关系": "family",
}

HOTJOB_CARD_KEY_LABELS = {
    "education": ["开始时间", "入学时间", "学校", "毕业院校"],
    "internships": ["公司名称", "实习公司", "工作单位"],
    "projects": ["项目名称"],
    "family": ["姓名"],
}


HOTJOB_DOM_HELPERS_JS = r"""
const clean = text => String(text || '').replace(/\s+/g, ' ').replace(/[：:]/g, '').trim();
const visible = el => {
  if (!el) return false;
  const rect = el.getBoundingClientRect();
  const style = getComputedStyle(el);
  return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
};
const ownText = el => clean(Array.from(el?.childNodes || [])
  .filter(node => node.nodeType === Node.TEXT_NODE)
  .map(node => node.textContent || '')
  .join(' '));
const exactText = (el, title) => {
  const text = clean(el?.innerText || el?.textContent || '');
  return text === title || ownText(el) === title;
};
const titleNodes = titles => Array.from(document.querySelectorAll(
  'h1,h2,h3,h4,h5,h6,legend,label,div,span'
)).filter(visible).filter(el => titles.some(title => exactText(el, title)));
const sectionRootForTitle = titles => {
  const roots = [];
  for (const heading of titleNodes(titles)) {
    let node = heading;
    for (let depth = 0; node && depth < 12; depth += 1, node = node.parentElement) {
      if (!node || node === document.body) break;
      const controls = node.querySelectorAll(
        '.ant-form-item,input:not([type=hidden]),textarea,select,.ant-select,.ant-calendar-picker,.ant-picker'
      ).length;
      if (!controls) continue;
      const rect = node.getBoundingClientRect();
      roots.push({root: node, controls, area: Math.max(1, rect.width * rect.height), depth});
      break;
    }
  }
  roots.sort((a, b) => a.controls - b.controls || a.area - b.area || a.depth - b.depth);
  return roots[0]?.root || null;
};
const fieldLabel = item => clean(
  item?.querySelector('.ant-form-item-label label, label')?.innerText
  || item?.querySelector('.ant-form-item-label label, label')?.textContent
  || ''
).replace(/[?*]/g, '').trim();
"""


HOTJOB_COUNT_SECTION_JS = f"""
((payload) => {{
  {HOTJOB_DOM_HELPERS_JS}
  const root = sectionRootForTitle(payload.titles || []);
  if (!root) return {{matched: false, count: 0}};
  const keyLabels = payload.keyLabels || [];
  let count = 0;
  for (const key of keyLabels) {{
    const matches = Array.from(root.querySelectorAll('.ant-form-item'))
      .filter(visible)
      .filter(item => {{
        const label = fieldLabel(item);
        return label === key || label.includes(key);
      }});
    count = Math.max(count, matches.length);
  }}
  if (!count) {{
    const controls = root.querySelectorAll(
      'input:not([type=hidden]),textarea,select,.ant-select,.ant-calendar-picker,.ant-picker'
    ).length;
    if (controls) count = 1;
  }}
  return {{matched: true, count}};
}})
"""


HOTJOB_HAS_SECTION_JS = f"""
((titles) => {{
  {HOTJOB_DOM_HELPERS_JS}
  return !!sectionRootForTitle(titles || []);
}})
"""

HOTJOB_SECTION_SNAPSHOT_JS = f"""
((items) => {{
  {HOTJOB_DOM_HELPERS_JS}
  const result = {{}};
  for (const item of items || []) {{
    const root = sectionRootForTitle(item.titles || []);
    if (!root) {{
      result[item.label] = {{matched: false, count: 0}};
      continue;
    }}
    let count = 0;
    for (const key of item.keyLabels || []) {{
      const matches = Array.from(root.querySelectorAll('.ant-form-item'))
        .filter(visible)
        .filter(formItem => {{
          const label = fieldLabel(formItem);
          return label === key || label.includes(key);
        }});
      count = Math.max(count, matches.length);
    }}
    if (!count) {{
      const controls = root.querySelectorAll(
        'input:not([type=hidden]),textarea,select,.ant-select,.ant-calendar-picker,.ant-picker'
      ).length;
      if (controls) count = 1;
    }}
    result[item.label] = {{matched: true, count}};
  }}
  return result;
}})
"""


HOTJOB_MARK_ADD_JS = f"""
((payload) => {{
  {HOTJOB_DOM_HELPERS_JS}
  document.querySelectorAll('[data-caa-hotjob-add]').forEach(
    el => el.removeAttribute('data-caa-hotjob-add')
  );
  const root = sectionRootForTitle(payload.titles || []);
  if (!root) return {{found: false}};
  const wanted = (payload.titles || []).map(title => title.replace(/经历|经验|关系/g, ''));
  const candidates = Array.from(root.querySelectorAll(
    'button,a,[role=button],.ant-btn,div,span'
  )).filter(visible).filter(el => {{
    const text = clean(el.innerText || el.textContent || '');
    if (!text || text.length > 50 || !/(添加|新增|增加)/.test(text)) return false;
    return wanted.some(token => text.includes(token))
      || /^(添加|新增|增加)$/.test(text);
  }});
  const candidate = candidates.sort((a, b) => {{
    const aText = clean(a.innerText || a.textContent || '');
    const bText = clean(b.innerText || b.textContent || '');
    return Number(!wanted.some(token => aText.includes(token)))
      - Number(!wanted.some(token => bText.includes(token)));
  }})[0];
  if (!candidate) return {{found: false}};
  const clickable = candidate.closest('button,a,[role=button],.ant-btn') || candidate;
  clickable.setAttribute('data-caa-hotjob-add', 'target');
  clickable.scrollIntoView({{block: 'center', inline: 'center'}});
  return {{found: true, text: clean(clickable.innerText || clickable.textContent || '')}};
}})
"""


HOTJOB_MARK_SAVE_JS = r"""
(() => {
  const clean = text => String(text || '').replace(/\s+/g, ' ').trim();
  const visible = el => {
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  document.querySelectorAll('[data-caa-hotjob-save]').forEach(
    el => el.removeAttribute('data-caa-hotjob-save')
  );
  const candidates = Array.from(document.querySelectorAll('button,a,[role=button],.ant-btn'))
    .filter(visible)
    .filter(el => clean(el.innerText || el.textContent || '') === '保存');
  const candidate = candidates[candidates.length - 1];
  if (!candidate) return {found: false};
  const statusText = () => Array.from(document.querySelectorAll('body *'))
    .filter(visible)
    .map(el => clean(el.innerText || el.textContent || ''))
    .filter(text => /(自动保存|保存成功|正在保存|保存中)/.test(text) && text.length < 100)
    .join('|');
  candidate.setAttribute('data-caa-hotjob-save', 'target');
  window.__caaHotjobSave = {
    before: statusText(),
    current: statusText(),
    sawSaving: false,
    done: false,
    mutationCount: 0,
  };
  window.__caaHotjobSaveObserver?.disconnect?.();
  window.__caaHotjobSaveObserver = new MutationObserver(() => {
    const state = window.__caaHotjobSave;
    if (!state) return;
    state.mutationCount += 1;
    state.current = statusText();
    if (/(正在保存|保存中)/.test(state.current)) state.sawSaving = true;
    if (
      /(自动保存成功|保存成功)/.test(state.current)
      && (state.sawSaving || state.current !== state.before)
    ) {
      state.done = true;
      window.__caaHotjobSaveObserver?.disconnect?.();
    }
  });
  window.__caaHotjobSaveObserver.observe(document.body, {
    subtree: true,
    childList: true,
    characterData: true,
    attributes: true,
  });
  return {found: true, before: window.__caaHotjobSave.before};
})()
"""


HOTJOB_AUDIT_JS = r"""
(items => {
  const clean = text => String(text || '')
    .replace(/\s+/g, ' ')
    .replace(/[：:，,./\-年月日]/g, '')
    .trim()
    .toLowerCase();
  const visible = el => {
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const visibleValue = el => {
    if (!el) return '';
    const tag = el.tagName?.toLowerCase();
    const type = (el.getAttribute?.('type') || '').toLowerCase();
    if (type === 'radio' || type === 'checkbox') {
      const group = el.name
        ? Array.from(document.querySelectorAll(`input[name="${CSS.escape(el.name)}"]`))
        : [el];
      const checked = group.find(input => input.checked);
      return checked?.closest('label,.ant-radio-wrapper,.ant-checkbox-wrapper')?.innerText
        || checked?.value
        || '';
    }
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return el.value || '';
    const input = el.querySelector?.('input:not([type=hidden]),textarea,select');
    if (input?.value) return input.value;
    return el.querySelector?.('.ant-select-selection-selected-value,.ant-select-selection-item')?.innerText
      || el.innerText
      || el.textContent
      || '';
  };
  const matched = (actual, expected) => {
    const got = clean(actual);
    const wanted = clean(expected);
    if (!wanted) return true;
    return got === wanted || got.includes(wanted) || wanted.includes(got);
  };
  const correctlyFilled = [];
  const mismatched = [];
  const unverified = [];
  for (const item of items || []) {
    if (item.action !== 'fill' || !item.value) continue;
    const selector = item.id
      ? `[data-caa-id="${CSS.escape(item.id)}"]`
      : '';
    const el = selector ? document.querySelector(selector) : null;
    const label = item.displayLabel || item.label || item.path || '未识别字段';
    if (!el) {
      unverified.push({label, path: item.path || '', reason: '保存后控件已重渲染，无法按原标记复核'});
      continue;
    }
    const actual = visibleValue(el);
    if (matched(actual, item.value)) {
      correctlyFilled.push({label, path: item.path || ''});
    } else {
      mismatched.push({label, path: item.path || '', reason: '保存后可见值与简历来源不一致'});
    }
  }
  const requiredEmpty = [];
  for (const formItem of Array.from(document.querySelectorAll('.ant-form-item')).filter(visible)) {
    const label = String(
      formItem.querySelector('.ant-form-item-label label,label')?.innerText || ''
    ).replace(/\s+/g, ' ').trim();
    const required = /\*/.test(label)
      || formItem.querySelector('[aria-required="true"],input[required],textarea[required],select[required]');
    if (!required) continue;
    const controls = Array.from(formItem.querySelectorAll(
      'input:not([type=hidden]),textarea,select,.ant-select'
    )).filter(visible);
    if (!controls.length) continue;
    const hasValue = controls.some(control => {
      const type = (control.getAttribute?.('type') || '').toLowerCase();
      if (type === 'radio' || type === 'checkbox') {
        const name = control.getAttribute('name');
        return name
          ? !!document.querySelector(`input[name="${CSS.escape(name)}"]:checked`)
          : !!control.checked;
      }
      return !!clean(visibleValue(control));
    });
    if (!hasValue && label && !requiredEmpty.includes(label)) requiredEmpty.push(label);
  }
  const privacyInput = Array.from(document.querySelectorAll('input[type=checkbox]')).find(input => {
    const text = input.closest('label,.ant-checkbox-wrapper,.ant-form-item')?.innerText || '';
    return /隐私政策|个人信息/.test(text);
  });
  const submitButtons = Array.from(document.querySelectorAll('button,a,[role=button],.ant-btn'))
    .filter(visible)
    .map(el => String(el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim())
    .filter(text => /^(最终提交|确认投递|立即投递|提交申请|提交|投递)$/.test(text));
  const attachmentCount = Array.from(document.querySelectorAll(
    '.ant-upload-list-item,.upload-list-item,[class*="upload"][class*="item"]'
  )).filter(visible).length;
  return {
    correctlyFilled,
    mismatched,
    unverified,
    requiredEmpty: requiredEmpty.slice(0, 80),
    privacyChecked: !!privacyInput?.checked,
    finalSubmitVisible: submitButtons.length > 0,
    finalSubmitLabels: [...new Set(submitButtons)].slice(0, 5),
    attachmentCount,
  };
})
"""


class HotjobAdapter:
    host_suffix = "wecruit.hotjob.cn"
    resume_route = "resumeOperation.html"
    section_titles = HOTJOB_SECTION_TITLES

    @classmethod
    def matches_url(cls, url):
        try:
            host = urllib.parse.urlparse(str(url or "")).hostname or ""
        except ValueError:
            return False
        return host == cls.host_suffix or host.endswith(f".{cls.host_suffix}")

    @classmethod
    def is_resume_page(cls, url):
        if not cls.matches_url(url):
            return False
        path = urllib.parse.urlparse(str(url or "")).path
        return cls.resume_route.lower() in path.lower()

    @classmethod
    def job_key(cls, url):
        parsed = urllib.parse.urlparse(str(url or ""))
        if not cls.matches_url(url):
            return None
        path_parts = [part for part in parsed.path.split("/") if part]
        tenant = path_parts[0] if path_parts and re.fullmatch(r"SU[0-9a-f]+", path_parts[0], re.I) else ""
        query = urllib.parse.parse_qs(parsed.query)
        post_id = (query.get("postId") or [""])[0]
        return (f"{parsed.hostname or ''}/{tenant}", post_id)

    @classmethod
    def _section_key(cls, label):
        if label in HOTJOB_SECTION_ALIASES:
            return HOTJOB_SECTION_ALIASES[label]
        for key, titles in cls.section_titles.items():
            if label in titles:
                return key
        return ""

    @classmethod
    def titles_for(cls, label):
        key = cls._section_key(label)
        return cls.section_titles.get(key, [label])

    @classmethod
    def wait_ready(cls, page, timeout=15000):
        page.wait_for_function(
            r"""() => {
  const text = document.body?.innerText || '';
  const controls = document.querySelectorAll(
    'input:not([type=hidden]),textarea,select,.ant-select,.ant-calendar-picker,.ant-picker'
  ).length;
  const spinning = document.querySelector('.ant-spin-spinning,[aria-busy="true"]');
  return /编辑简历|个人基本信息/.test(text)
    && /教育经历/.test(text)
    && controls >= 10
    && !spinning;
}""",
            timeout=timeout,
        )

    @classmethod
    def has_section(cls, page, label):
        return bool(page.evaluate(HOTJOB_HAS_SECTION_JS, cls.titles_for(label)))

    @classmethod
    def count_section_entries(cls, page, label):
        key = cls._section_key(label)
        payload = {
            "titles": cls.titles_for(label),
            "keyLabels": HOTJOB_CARD_KEY_LABELS.get(key, []),
        }
        result = page.evaluate(HOTJOB_COUNT_SECTION_JS, payload)
        if not isinstance(result, dict) or not result.get("matched"):
            return None
        return int(result.get("count") or 0)

    @classmethod
    def section_snapshot(cls, page, labels):
        payload = []
        for label in labels:
            key = cls._section_key(label)
            payload.append({
                "label": label,
                "titles": cls.titles_for(label),
                "keyLabels": HOTJOB_CARD_KEY_LABELS.get(key, []),
            })
        result = page.evaluate(HOTJOB_SECTION_SNAPSHOT_JS, payload)
        return result if isinstance(result, dict) else {}

    @classmethod
    def mark_add_control(cls, page, label):
        return page.evaluate(
            HOTJOB_MARK_ADD_JS,
            {"titles": cls.titles_for(label)},
        )

    @classmethod
    def supports_batch_add(cls, label):
        return cls._section_key(label) in {"education", "internships", "projects", "family"}

    @classmethod
    def save(cls, page, timeout=12000):
        marked = page.evaluate(HOTJOB_MARK_SAVE_JS)
        if not isinstance(marked, dict) or not marked.get("found"):
            return {
                "attempted": False,
                "saved": False,
                "reason": "未找到 Hotjob 页面“保存”按钮",
            }
        locator = page.locator('[data-caa-hotjob-save="target"]').first
        locator.click(timeout=4000)
        try:
            page.wait_for_function(
                "() => window.__caaHotjobSave?.done === true",
                timeout=timeout,
            )
        except Exception:
            state = page.evaluate("() => window.__caaHotjobSave || null")
            page.evaluate("() => window.__caaHotjobSaveObserver?.disconnect?.()")
            return {
                "attempted": True,
                "saved": False,
                "reason": "点击保存后未观察到本次新增的保存成功状态",
                "state": {
                    "sawSaving": bool((state or {}).get("sawSaving")),
                    "mutationCount": int((state or {}).get("mutationCount") or 0),
                },
            }
        state = page.evaluate("() => window.__caaHotjobSave || null")
        return {
            "attempted": True,
            "saved": True,
            "reason": "已观察到本次保存成功状态",
            "state": {
                "sawSaving": bool((state or {}).get("sawSaving")),
                "mutationCount": int((state or {}).get("mutationCount") or 0),
            },
        }

    @classmethod
    def audit(cls, page, plan):
        return page.evaluate(HOTJOB_AUDIT_JS, plan or [])

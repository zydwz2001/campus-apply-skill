import urllib.parse


ZHIYE_SECTION_TITLES = {
    "personal": ["个人信息", "基本信息"],
    "education": ["教育经历", "教育背景"],
    "campus": ["在校职务", "校园经历", "在校经历"],
    "internships": ["实习经历", "实习经验"],
    "work": ["工作经历", "工作经验"],
    "projects": ["项目经历", "项目经验"],
    "awards": ["获奖情况", "获奖经历", "奖项荣誉", "荣誉奖励", "获奖"],
    "languages": ["语言能力", "语言证书"],
    "certificates": ["职业资格证书", "资格证书", "证书"],
    "publications": ["论文/期刊", "论文期刊", "论文"],
    "family": ["家庭情况", "家庭成员"],
    "self_evaluation": ["自我评价", "自我介绍"],
    "portfolio": ["作品", "作品集"],
    "attachments": ["附件", "简历附件"],
}

ZHIYE_SECTION_ALIASES = {
    "教育背景": "education",
    "教育经历": "education",
    "实习经历": "internships",
    "实习经验": "internships",
    "工作经历": "work",
    "工作经验": "work",
    "项目经历": "projects",
    "项目经验": "projects",
    "获奖": "awards",
    "获奖情况": "awards",
    "获奖经历": "awards",
    "奖项荣誉": "awards",
    "荣誉奖励": "awards",
    "语言能力": "languages",
    "自我评价": "self_evaluation",
    "作品": "portfolio",
    "作品集": "portfolio",
}


ZHIYE_DOM_HELPERS_JS = r"""
const clean = text => String(text || '')
  .replace(/\s+/g, ' ')
  .replace(/[：:]/g, '')
  .trim();
const visible = el => {
  if (!el) return false;
  const rect = el.getBoundingClientRect();
  const style = getComputedStyle(el);
  return rect.width > 0 && rect.height > 0
    && style.display !== 'none' && style.visibility !== 'hidden';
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
const recordCards = root => Array.from(root?.querySelectorAll('.form.oneLineFormStyle') || [])
  .filter(visible)
  .filter((card, index, cards) => !cards.some(
    (other, otherIndex) => otherIndex !== index && other.contains(card)
  ));
const sectionRootForTitles = titles => {
  const candidates = [];
  for (const heading of titleNodes(titles)) {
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
        depth,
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
"""


ZHIYE_HAS_SECTION_JS = f"""
((titles) => {{
  {ZHIYE_DOM_HELPERS_JS}
  return !!sectionRootForTitles(titles || []);
}})
"""


ZHIYE_SECTION_SNAPSHOT_JS = f"""
((items) => {{
  {ZHIYE_DOM_HELPERS_JS}
  const result = {{}};
  for (const item of items || []) {{
    const root = sectionRootForTitles(item.titles || []);
    if (!root) {{
      result[item.label] = {{matched: false, count: 0}};
      continue;
    }}
    const cards = recordCards(root);
    const controls = Array.from(root.querySelectorAll(
      'input:not([type=hidden]),textarea,select,.phoenix-select'
    )).filter(visible);
    result[item.label] = {{
      matched: true,
      count: cards.length || (controls.length ? 1 : 0),
    }};
  }}
  return result;
}})
"""


ZHIYE_MARK_ADD_JS = f"""
((payload) => {{
  {ZHIYE_DOM_HELPERS_JS}
  document.querySelectorAll('[data-caa-zhiye-add]').forEach(
    el => el.removeAttribute('data-caa-zhiye-add')
  );
  const root = sectionRootForTitles(payload.titles || []);
  if (!root) return {{found: false}};
  const sectionTokens = (payload.titles || []).map(
    title => title.replace(/经历|经验|情况/g, '')
  ).filter(Boolean);
  const candidates = Array.from(root.querySelectorAll(
    'button,a,[role=button],.phoenix-button,div,span'
  )).filter(visible).filter(el => {{
    const text = clean(el.innerText || el.textContent || '');
    if (!text || text.length > 60 || !/(添加|新增|增加|继续添加|\\+)/.test(text)) return false;
    if (/(删除|移除|取消|保存|提交)/.test(text)) return false;
    return sectionTokens.some(token => text.includes(token))
      || /^(添加|新增|增加|继续添加|\\+|添加一条|新增一条)$/.test(text);
  }}).sort((a, b) => {{
    const aText = clean(a.innerText || a.textContent || '');
    const bText = clean(b.innerText || b.textContent || '');
    const aSpecific = sectionTokens.some(token => aText.includes(token));
    const bSpecific = sectionTokens.some(token => bText.includes(token));
    const aRect = a.getBoundingClientRect();
    const bRect = b.getBoundingClientRect();
    return Number(bSpecific) - Number(aSpecific)
      || (aRect.width * aRect.height) - (bRect.width * bRect.height);
  }});
  const candidate = candidates[0];
  if (!candidate) return {{found: false}};
  const clickable = candidate.closest(
    'button,a,[role=button],.phoenix-button'
  ) || candidate;
  clickable.setAttribute('data-caa-zhiye-add', 'target');
  clickable.scrollIntoView({{block: 'center', inline: 'nearest'}});
  return {{found: true, text: clean(clickable.innerText || clickable.textContent || '')}};
}})
"""


ZHIYE_MARK_SAFE_EXCESS_DELETE_JS = f"""
((payload) => {{
  {ZHIYE_DOM_HELPERS_JS}
  document.querySelectorAll('[data-caa-zhiye-delete]').forEach(
    el => el.removeAttribute('data-caa-zhiye-delete')
  );
  const root = sectionRootForTitles(payload.titles || []);
  if (!root) return {{removable: false, reason: '未识别到精确 section'}};
  const cards = recordCards(root);
  const target = Math.max(0, Number(payload.target || 0));
  if (cards.length <= target) return {{removable: false, reason: '页面没有多余记录卡'}};
  const fingerprint = card => {{
    const values = Array.from(card.querySelectorAll(
      'input:not([type=hidden]):not([type=file]),textarea,select'
    )).filter(visible).map(control => {{
    const type = (control.getAttribute('type') || '').toLowerCase();
    if (type === 'checkbox' || type === 'radio') return control.checked ? clean(control.value || 'checked') : '';
    return clean(control.value || '');
    }}).filter(Boolean);
    const customValues = Array.from(card.querySelectorAll('.phoenix-select'))
      .filter(visible)
      .map(control => clean(control.innerText || control.textContent || ''))
      .filter(value => value && !/^请选择/.test(value));
    return values.concat(customValues).join('|');
  }};
  const trailing = cards[cards.length - 1];
  const trailingFingerprint = fingerprint(trailing);
  const duplicate = !!trailingFingerprint && cards.slice(0, -1).some(
    card => fingerprint(card) === trailingFingerprint
  );
  const blank = !trailingFingerprint;
  if (!blank && !duplicate) {{
    return {{
      removable: false,
      reason: '多余的末张卡片既非空白，也未与前序卡片完全重复',
    }};
  }}
  const candidates = Array.from(trailing.querySelectorAll(
    'button,a,[role=button],.phoenix-button,div,span'
  )).filter(visible).filter(el => {{
    const text = clean(el.innerText || el.textContent || '');
    return text.length <= 30 && /^(删除|移除|删除本条|删除该条)$/.test(text);
  }});
  const candidate = candidates.sort((a, b) => {{
    const ar = a.getBoundingClientRect();
    const br = b.getBoundingClientRect();
    return (ar.width * ar.height) - (br.width * br.height);
  }})[0];
  if (!candidate) {{
    return {{removable: false, reason: '已确认末张卡片可安全清理，但未找到卡内删除按钮'}};
  }}
  const clickable = candidate.closest(
    'button,a,[role=button],.phoenix-button'
  ) || candidate;
  clickable.setAttribute('data-caa-zhiye-delete', 'target');
  clickable.scrollIntoView({{block: 'center', inline: 'nearest'}});
  return {{
    removable: true,
    reason: blank ? '末张卡片为空白' : '末张卡片与前序卡片完全重复',
    before: cards.length,
  }};
}})
"""


ZHIYE_AUDIT_JS = r"""
(items => {
  const compact = text => String(text || '').replace(/\s+/g, ' ').trim();
  const normalized = text => compact(text)
    .replace(/[：:，,。./\-年月日（）()\[\]]/g, '')
    .toLowerCase();
  const visible = el => {
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0
      && style.display !== 'none' && style.visibility !== 'hidden';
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
      return checked?.closest(
        'label,.phoenix-radio,.phoenix-checkbox,[role=radio],[role=checkbox]'
      )?.innerText || checked?.value || '';
    }
    if ((tag === 'input' || tag === 'textarea' || tag === 'select') && el.value) {
      return el.value;
    }
    const field = el.closest(
      '.form-part,.form-item,.form-item-container,[class*="formItem"],[class*="form-item"]'
    ) || el.parentElement || el;
    const input = field.querySelector?.('input:not([type=hidden]),textarea,select');
    if (input?.value) return input.value;
    const custom = el.closest('.phoenix-select,[class*="select"],[class*="picker"]')
      || field.querySelector?.('.phoenix-select,[class*="select"],[class*="picker"]');
    return custom?.innerText || custom?.textContent || field.innerText || field.textContent || '';
  };
  const matches = (actual, expected) => {
    const got = normalized(actual);
    const wanted = normalized(expected);
    return !!wanted && (got === wanted || got.includes(wanted));
  };
  const correctlyFilled = [];
  const mismatched = [];
  const unverified = [];
  for (const item of items || []) {
    if (item.action !== 'fill' || !item.value) continue;
    const el = item.id
      ? document.querySelector(`[data-caa-id="${CSS.escape(item.id)}"]`)
      : null;
    const label = item.displayLabel || item.label || item.path || '未识别字段';
    const identity = {
      id: item.id || '',
      label,
      path: item.path || '',
      locatorKey: item.locatorKey || '',
      cardIndex: item.cardIndex,
    };
    if (!el) {
      unverified.push({...identity, reason: '控件重渲染后无法按记录卡身份复核'});
      continue;
    }
    const actual = compact(visibleValue(el));
    if (!actual) {
      unverified.push({...identity, reason: '写后没有可读的可见值'});
    } else if (matches(actual, item.value)) {
      correctlyFilled.push(identity);
    } else {
      mismatched.push({
        ...identity,
        reason: '写后可见值与简历来源不一致',
        actual: actual.slice(0, 300),
      });
    }
  }
  const requiredEmpty = [];
  const fieldContainers = Array.from(document.querySelectorAll(
    '.form-part,.form-item,.form-item-container,[class*="formItem"],[class*="form-item"]'
  )).filter(visible);
  for (const field of fieldContainers) {
    const label = compact(
      field.querySelector('label,[data-form-field-i18n-name]')?.innerText || ''
    );
    const required = /\*/.test(label)
      || field.querySelector('[aria-required="true"],input[required],textarea[required],select[required]');
    if (!required) continue;
    const controls = Array.from(field.querySelectorAll(
      'input:not([type=hidden]),textarea,select,.phoenix-select'
    )).filter(visible);
    if (!controls.length) continue;
    const hasValue = controls.some(control => normalized(visibleValue(control)));
    const cleanLabel = label.replace(/\*/g, '').trim();
    if (!hasValue && cleanLabel && !requiredEmpty.includes(cleanLabel)) {
      requiredEmpty.push(cleanLabel);
    }
  }
  const privacyInput = Array.from(document.querySelectorAll('input[type=checkbox]'))
    .find(input => /隐私|个人信息|声明|协议/.test(
      input.closest('label,.phoenix-checkbox,.form-part')?.innerText || ''
    ));
  const submitButtons = Array.from(document.querySelectorAll(
    'button,a,[role=button],.phoenix-button'
  )).filter(visible)
    .map(el => compact(el.innerText || el.textContent || ''))
    .filter(text => /^(最终提交|确认投递|立即投递|提交申请|提交|投递)$/.test(text));
  const attachmentCount = Array.from(document.querySelectorAll(
    '.upload-list-item,.file-list-item,[class*="upload"][class*="item"],[class*="file"][class*="item"]'
  )).filter(visible).length;
  return {
    correctlyFilled,
    mismatched,
    unverified,
    requiredEmpty: requiredEmpty.slice(0, 80),
    privacyChecked: privacyInput ? !!privacyInput.checked : null,
    finalSubmitVisible: submitButtons.length > 0,
    finalSubmitLabels: [...new Set(submitButtons)].slice(0, 5),
    attachmentCount,
  };
})
"""


class ZhiyeAdapter:
    host_suffix = "zhiye.com"
    section_titles = ZHIYE_SECTION_TITLES

    @classmethod
    def matches_url(cls, url):
        try:
            host = urllib.parse.urlparse(str(url or "")).hostname or ""
        except ValueError:
            return False
        return host == cls.host_suffix or host.endswith(f".{cls.host_suffix}")

    @classmethod
    def _section_key(cls, label):
        if label in ZHIYE_SECTION_ALIASES:
            return ZHIYE_SECTION_ALIASES[label]
        for key, titles in cls.section_titles.items():
            if label in titles:
                return key
        return ""

    @classmethod
    def titles_for(cls, label):
        key = cls._section_key(label)
        return cls.section_titles.get(key, [label])

    @classmethod
    def has_section(cls, page, label):
        return bool(page.evaluate(ZHIYE_HAS_SECTION_JS, cls.titles_for(label)))

    @classmethod
    def count_section_entries(cls, page, label):
        result = cls.section_snapshot(page, [label]).get(label) or {}
        if not result.get("matched"):
            return None
        return int(result.get("count") or 0)

    @classmethod
    def section_snapshot(cls, page, labels):
        payload = [
            {"label": label, "titles": cls.titles_for(label)}
            for label in labels
        ]
        result = page.evaluate(ZHIYE_SECTION_SNAPSHOT_JS, payload)
        return result if isinstance(result, dict) else {}

    @classmethod
    def mark_add_control(cls, page, label):
        return page.evaluate(
            ZHIYE_MARK_ADD_JS,
            {"titles": cls.titles_for(label)},
        )

    @classmethod
    def mark_safe_excess_delete(cls, page, label, target):
        return page.evaluate(
            ZHIYE_MARK_SAFE_EXCESS_DELETE_JS,
            {"titles": cls.titles_for(label), "target": int(target or 0)},
        )

    @classmethod
    def audit(cls, page, plan):
        return page.evaluate(ZHIYE_AUDIT_JS, plan or [])

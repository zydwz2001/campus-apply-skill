import urllib.parse


FEISHU_AUDIT_JS = r"""
(async items => {
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  await new Promise(resolve => requestAnimationFrame(
    () => requestAnimationFrame(resolve)
  ));
  await sleep(80);

  const clean = value => String(value || '')
    .replace(/\u00a0/g, ' ')
    .replace(/\s+/g, '')
    .trim();
  const visible = el => {
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return rect.width > 0 && rect.height > 0
      && style.display !== 'none' && style.visibility !== 'hidden';
  };
  const dateParts = value => {
    const match = String(value || '').match(/(\d{4})\D+(\d{1,2})(?:\D+(\d{1,2}))?/);
    if (!match) return null;
    return {
      year: match[1],
      month: String(Number(match[2])).padStart(2, '0'),
      day: match[3] ? String(Number(match[3])).padStart(2, '0') : ''
    };
  };
  const visibleValue = el => {
    if (!el) return '';
    const tag = (el.tagName || '').toLowerCase();
    const type = (el.getAttribute?.('type') || '').toLowerCase();
    if (type === 'radio' || type === 'checkbox') {
      const group = el.name
        ? Array.from(document.querySelectorAll(`input[name="${CSS.escape(el.name)}"]`))
        : [el];
      const checked = group.find(input => input.checked);
      return checked?.closest('label,.ud__radio__wrapper,.ud__checkbox__wrapper')?.innerText
        || checked?.value
        || '';
    }
    if (tag === 'input' || tag === 'textarea' || tag === 'select') {
      if (el.value) return el.value;
      const selectRoot = el.closest(
        '.ud__select,.ant-select,.el-select,[role=combobox],[class*="select"]'
      );
      if (selectRoot) {
        return selectRoot.querySelector(
          '.ud__select__selected-value,.ant-select-selection-item,.el-select__selected-item,'
          + '[class*="selected-value"],[class*="selection-item"]'
        )?.innerText || '';
      }
      return '';
    }
    const input = el.querySelector?.('input:not([type=hidden]),textarea,select');
    if (input?.value) return input.value;
    return el.querySelector?.(
      '.ud__select__selected-value,[class*="select"][class*="value"],[role=combobox]'
    )?.innerText || el.innerText || el.textContent || '';
  };
  const matches = (actual, expected, path) => {
    const got = clean(actual);
    const wanted = clean(expected);
    if (!wanted) return true;
    if (/\.(?:start_date|end_date)$/.test(String(path || ''))) {
      const gotDate = dateParts(actual);
      const wantedDate = dateParts(expected);
      if (gotDate && wantedDate) {
        if (gotDate.year !== wantedDate.year || gotDate.month !== wantedDate.month) return false;
        return !gotDate.day || !wantedDate.day || gotDate.day === wantedDate.day;
      }
    }
    return got === wanted;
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
    if (!el || !visible(el)) {
      unverified.push({
        label,
        path: item.path || '',
        reason: '飞书页面重渲染后未能按卡片和字段身份重新定位控件'
      });
      continue;
    }
    const actual = visibleValue(el);
    if (matches(actual, item.value, item.path)) {
      correctlyFilled.push({label, path: item.path || '', actual});
    } else {
      mismatched.push({
        label,
        path: item.path || '',
        actual,
        expected: item.value,
        reason: actual
          ? '飞书页面可见值与简历来源不一致'
          : '飞书页面未保留已写入的值'
      });
    }
  }

  const requiredEmpty = [];
  const formItems = Array.from(document.querySelectorAll(
    '.ud-formily-item,.form-item,.ant-form-item,.el-form-item'
  )).filter(visible);
  for (const formItem of formItems) {
    const label = String(
      formItem.querySelector(
        'label,[data-form-field-i18n-name],.ud-formily-item-label,[class*="form-item-label"]'
      )?.innerText
      || formItem.getAttribute('data-form-field-i18n-name')
      || ''
    ).replace(/\s+/g, ' ').trim();
    const required = !!formItem.querySelector(
      '[aria-required="true"],input[required],textarea[required],select[required]'
    ) || /\*/.test(label) || /required/i.test(formItem.className || '');
    if (!required) continue;
    const controls = Array.from(formItem.querySelectorAll(
      'input:not([type=hidden]),textarea,select,[role=combobox]'
    )).filter(visible);
    if (!controls.length) continue;
    const hasValue = controls.some(control => {
      const type = (control.getAttribute?.('type') || '').toLowerCase();
      if (type === 'radio' || type === 'checkbox') return !!control.checked;
      return !!clean(visibleValue(control));
    });
    if (!hasValue && label && !requiredEmpty.includes(label)) requiredEmpty.push(label);
  }

  const privacyInput = Array.from(document.querySelectorAll('input[type=checkbox]'))
    .filter(visible)
    .find(input => {
      const text = input.closest('label,.ud__checkbox__wrapper,.ud-formily-item')?.innerText || '';
      return /隐私|个人信息|声明|协议/.test(text);
    });
  const finalSubmitLabels = Array.from(document.querySelectorAll('button,a,[role=button]'))
    .filter(visible)
    .map(el => String(el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim())
    .filter(text => /^(提交简历|最终提交|确认投递|立即投递|提交申请|提交|投递)$/.test(text));

  const attachmentNames = [];
  for (const node of Array.from(document.querySelectorAll('a,span,div'))) {
    if (!visible(node)) continue;
    const text = String(node.innerText || node.textContent || '').replace(/\s+/g, ' ').trim();
    if (!text || text.length > 220 || !/\.(pdf|doc|docx)$/i.test(text)) continue;
    const childHasFilename = Array.from(node.children || []).some(child => {
      const childText = String(child.innerText || child.textContent || '').replace(/\s+/g, ' ').trim();
      return childText && childText.length <= 220 && /\.(pdf|doc|docx)$/i.test(childText);
    });
    if (!childHasFilename && !attachmentNames.includes(text)) attachmentNames.push(text);
  }

  return {
    correctlyFilled,
    mismatched,
    unverified,
    requiredEmpty: requiredEmpty.slice(0, 80),
    privacyChecked: privacyInput ? !!privacyInput.checked : null,
    finalSubmitVisible: finalSubmitLabels.length > 0,
    finalSubmitLabels: [...new Set(finalSubmitLabels)].slice(0, 5),
    attachmentCount: attachmentNames.length,
    attachmentNames: attachmentNames.slice(0, 10)
  };
})
"""


class FeishuAdapter:
    host_suffix = "jobs.feishu.cn"

    @classmethod
    def matches_url(cls, url):
        try:
            host = urllib.parse.urlparse(str(url or "")).hostname or ""
        except ValueError:
            return False
        return host == cls.host_suffix or host.endswith(f".{cls.host_suffix}")

    @staticmethod
    def save(_page):
        return {
            "attempted": False,
            "saved": None,
            "reason": "飞书申请表未提供与最终提交分离的统一保存动作；仅执行当前页面写后读回",
        }

    @classmethod
    def audit(cls, page, plan):
        return page.evaluate(FEISHU_AUDIT_JS, plan or [])

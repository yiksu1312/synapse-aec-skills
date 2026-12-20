// Share only the interface language across viewers in this browser storage area.
const languageKey = 'synapse-aec.viewer.language';

function savedLanguage() {
  try {
    return localStorage.getItem(languageKey) === 'zh-CN' ? 'zh-CN' : 'en';
  } catch {
    // Some browsers block storage for local files.
    return 'en';
  }
}

function tr(en, zh) {
  return document.documentElement.lang === 'zh-CN' ? zh : en;
}

// Capture the English labels before the viewer starts rendering dynamic content.
// Drawing text, edits and exported records are never part of these bindings.
function prepareLanguage() {
  const button = document.getElementById('language');
  const bindings = [];
  for (const attr of ['text', 'aria-label', 'placeholder', 'alt']) {
    const key = 'data-zh-' + attr;
    for (const node of document.querySelectorAll('[' + key + ']')) {
      const isText = attr === 'text';
      const en = isText ? node.textContent : node.getAttribute(attr);
      const zh = node.getAttribute(key);
      bindings.push(() => {
        if (isText) node.textContent = tr(en, zh);
        else node.setAttribute(attr, tr(en, zh));
      });
    }
  }
  return function apply(lang) {
    document.documentElement.lang = lang;
    button.textContent = tr('中文', 'English');
    button.lang = tr('zh-CN', 'en');
    button.title = tr('Switch to Chinese', '切换为英文');
    for (const update of bindings) update();
  };
}

const applyLanguage = prepareLanguage();
applyLanguage(savedLanguage());

function bindLanguage(render) {
  document.getElementById('language').addEventListener('click', () => {
    const lang = tr('zh-CN', 'en');
    applyLanguage(lang);
    render();
    try {
      localStorage.setItem(languageKey, lang);
    } catch {
      // Keep the switch usable even if persistence is unavailable.
    }
  });
}

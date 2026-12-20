// English on every fresh open, even in a Chinese browser or a file:// sandbox.
// Only bind known interface elements. Never translate the drawing or form values.
function tr(en, zh) {
  return document.documentElement.lang === 'zh-CN' ? zh : en;
}

function bindLanguage(render) {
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
  button.addEventListener('click', () => {
    document.documentElement.lang = tr('zh-CN', 'en');
    button.textContent = tr('中文', 'English');
    button.lang = tr('zh-CN', 'en');
    button.title = tr('Switch to Chinese', '切换为英文');
    for (const update of bindings) update();
    render();
  });
}

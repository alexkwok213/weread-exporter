// Runs the page's inline script against a minimal DOM stub so the refresh
// button can be exercised without a browser. Usage:
//   node ui_refresh_harness.js <page.html> <mode>
// mode = "online" (fetch succeeds) | "offline" (fetch rejects)
// Exits non-zero and prints a marker on the first broken expectation.
'use strict';
const fs = require('fs');
const vm = require('vm');

const [pagePath, mode] = process.argv.slice(2);
if (!pagePath || !mode) {
  console.error('usage: node ui_refresh_harness.js <page.html> <online|offline>');
  process.exit(2);
}

const html = fs.readFileSync(pagePath, 'utf8');
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
if (scripts.length !== 1) {
  console.log('FAIL expected exactly one inline script, found ' + scripts.length);
  process.exit(1);
}
const code = scripts[0];

// Every element the page marks up, so $('x') never returns null.
const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);

function makeElement(id) {
  const element = {
    id,
    value: id === 'limit' ? '3' : '',
    textContent: '',
    innerHTML: '',
    checked: false,
    disabled: false,
    title: '',
    dataset: {},
    style: {},
    tagName: 'DIV',
    addEventListener() {},
    removeEventListener() {},
    appendChild() {},
    click() {},
  };
  element.parentElement = { title: '' };
  element.classList = { add() {}, remove() {}, toggle() {}, contains: () => false };
  return element;
}

const elements = new Map(ids.map(id => [id, makeElement(id)]));
const documentListeners = new Map();
const windowListeners = new Map();

const documentStub = {
  getElementById(id) {
    return elements.get(id) || null;
  },
  addEventListener(type, handler) {
    documentListeners.set(type, handler);
  },
  querySelector: () => null,
  querySelectorAll: () => [],
  body: makeElement('body'),
};

const STATE_PAYLOAD = {
  ok: true,
  books: [
    { id: 'a:1', book_id: '1', account: 'a', title: '样例书', author: '', root: '',
      ready: true, status: '下载完成，可导出', downloaded: 2, expected: 2,
      fingerprint: 'f', exported: false, epub: '' },
  ],
  config: { auto: false, open_after_export: false, max_concurrent: 2 },
  android: {},
  reader: 'WPS Office',
  error: '',
  last_checked: '00:00:00',
};

let fetchCalls = 0;
const sandbox = {
  console,
  document: documentStub,
  navigator: { clipboard: { writeText: async () => {} } },
  setTimeout: (fn, ms) => setTimeout(fn, Math.min(ms || 0, 5)),
  clearTimeout,
  setInterval: () => 0,
  clearInterval: () => {},
  AbortController,
  Promise,
  Number,
  String,
  Set,
  Date,
  JSON,
  Math,
  fetch: async () => {
    fetchCalls += 1;
    if (mode === 'offline') throw new TypeError('Failed to fetch');
    return {
      status: 200,
      ok: true,
      json: async () => STATE_PAYLOAD,
    };
  },
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
sandbox.window.addEventListener = (type, handler) => windowListeners.set(type, handler);

const failures = [];
function expect(label, condition, detail) {
  if (!condition) failures.push(label + (detail ? ' -> ' + detail : ''));
}

(async () => {
  vm.createContext(sandbox);
  try {
    vm.runInContext(code, sandbox, { filename: 'page-inline.js' });
  } catch (error) {
    console.log('FAIL inline script threw: ' + error.message);
    process.exit(1);
  }

  // Let load(true).then(schedule) and the trailing pollExtract settle.
  for (let i = 0; i < 6; i += 1) await new Promise(r => setTimeout(r, 20));

  const refresh = elements.get('refresh');
  const notice = elements.get('connNotice');
  const status = elements.get('status');

  expect('load() should have issued at least one request', fetchCalls >= 1, 'calls=' + fetchCalls);

  if (mode === 'online') {
    expect('notice stays empty when the service answers', notice.innerHTML === '',
      JSON.stringify(notice.innerHTML));
    expect('refresh label restored', refresh.textContent === '刷新书籍', refresh.textContent);
    expect('refresh re-enabled', refresh.disabled === false, String(refresh.disabled));
    expect('no error text in status', !/error/.test(status.innerHTML), status.innerHTML);
  } else {
    expect('notice shows a connection error', /无法连接本地服务/.test(notice.innerHTML),
      JSON.stringify(notice.innerHTML));
    expect('notice offers a retry button', /retryConn/.test(notice.innerHTML), notice.innerHTML);
    expect('refresh label restored after failure', refresh.textContent === '刷新书籍',
      refresh.textContent);
    expect('refresh re-enabled after failure', refresh.disabled === false, String(refresh.disabled));
    expect('status surfaces the failure', /无法连接本地服务/.test(status.innerHTML),
      status.innerHTML);
  }

  // Clicking the button must always come back to a usable state.
  refresh.disabled = false;
  refresh.textContent = '刷新书籍';
  if (typeof refresh.onclick !== 'function') {
    expect('refresh button has a click handler', false);
  } else {
    await refresh.onclick();
    for (let i = 0; i < 6; i += 1) await new Promise(r => setTimeout(r, 20));
    expect('click leaves the label usable', refresh.textContent === '刷新书籍', refresh.textContent);
    expect('click leaves the button enabled', refresh.disabled === false, String(refresh.disabled));
  }

  if (failures.length) {
    console.log('FAIL ' + failures.join(' | '));
    process.exit(1);
  }
  console.log('OK refresh flow survives mode=' + mode);
})();

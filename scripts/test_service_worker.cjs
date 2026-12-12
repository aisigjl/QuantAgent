const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');
const { resolve } = require('node:path');

function worker({ offline = false } = {}) {
  const events = {}, stored = [], deleted = [], requests = [];
  const shell = { html: 'offline shell' }, asset = { javascript: 'cached' };
  const source = readFileSync(resolve(__dirname, '../frontend/service-worker.js'), 'utf8')
    .replace('__BUILD_VERSION__', 'test')
    .replace('__PRECACHE_ASSETS__', '["/assets/main-abc.js"]');
  vm.runInNewContext(source, {
    URL, Response,
    self: { location: { origin: 'http://localhost:8000' }, clients: { claim: async () => {} }, addEventListener: (type, fn) => events[type] = fn },
    caches: {
      keys: async () => ['quantagent-shell-old', 'quantagent-shell-test', 'unrelated-app'],
      delete: async (name) => deleted.push(name),
      open: async () => ({ addAll: async (paths) => stored.push(...paths), match: async (key) => key === '/' ? shell : key.url?.endsWith('/assets/main-abc.js') ? asset : undefined }),
    },
    fetch: async (request) => { requests.push(request); if (offline) throw Error('offline'); return { network: true }; },
  });
  function dispatch(path, mode = 'cors', method = 'GET') {
    let response;
    const url = new URL(path, 'http://localhost:8000').href;
    events.fetch({ request: { url, mode, method }, respondWith: (value) => response = value });
    return response;
  }
  return { events, stored, deleted, requests, shell, asset, dispatch };
}

test('precache contains static shell but no market or account API data', async () => {
  const w = worker(); let done;
  w.events.install({ waitUntil: (value) => done = value }); await done;
  assert.ok(w.stored.includes('/'));
  assert.ok(w.stored.includes('/assets/main-abc.js'));
  assert.ok(w.stored.includes('/icons/icon-192.png'));
  assert.ok(w.stored.every((path) => !path.startsWith('/api/')));
});
test('API, writes, foreign origins and unknown paths are never intercepted', () => {
  const w = worker();
  for (const path of ['/api/v1/alerts', '/api/v1/finance/accounts', '/api/v1/settings/llm', 'https://example.org/assets/main-abc.js', '/private.json']) {
    assert.equal(w.dispatch(path), undefined);
  }
  assert.equal(w.dispatch('/market', 'navigate', 'POST'), undefined);
  assert.equal(w.dispatch('/assets/main-abc.js?private=1'), undefined);
});
test('offline app navigation falls back to shell and versioned JS is cached', async () => {
  const w = worker({ offline: true });
  assert.equal(await w.dispatch('/stock/600519?source=watch', 'navigate'), w.shell);
  assert.equal(await w.dispatch('/assets/main-abc.js'), w.asset);
  assert.equal(w.dispatch('/unknown', 'navigate'), undefined);
});
test('online navigation uses network rather than stale HTML', async () => {
  const w = worker();
  assert.equal((await w.dispatch('/portfolio', 'navigate')).network, true);
});
test('activation removes only previous QuantAgent shell caches', async () => {
  const w = worker(); let done;
  w.events.activate({ waitUntil: (value) => done = value }); await done;
  assert.deepEqual(w.deleted, ['quantagent-shell-old']);
});

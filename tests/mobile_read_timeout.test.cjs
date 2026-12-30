// Run: node tests/mobile_read_timeout.test.cjs [path/to/mobile_view.py]
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(process.argv[2] || path.join(__dirname, '..', 'mobile_view.py'), 'utf8');
const script = source.match(/SCRIPT = '''\r?\n([\s\S]*?)'''\.encode\('utf-8'\)/);
assert.ok(script, 'mobile browser script exists');
const client = new vm.Script(script[1], {filename: 'screen.js'});
const drain = () => new Promise(resolve => setImmediate(resolve));

async function scenario(stallInBody, pauseHidden = false) {
    const nodes = new Map(), timers = new Map(), calls = [], listeners = new Map();
    let time = 0, next = 0, sessions = 0;
    const element = () => ({
        children: new Map(), dataset: {}, classList: {toggle() {}},
        querySelector(key) {
            if (!this.children.has(key)) this.children.set(key, element());
            return this.children.get(key);
        },
        querySelectorAll: () => [], addEventListener() {},
        replaceChildren() {}, removeAttribute(key) { delete this[key]; }
    });
    const document = {
        hidden: false, addEventListener(name, fn) { listeners.set(name, fn); }, querySelectorAll: () => [],
        querySelector(key) {
            if (!nodes.has(key)) nodes.set(key, element());
            return nodes.get(key);
        }
    };
    function stalled(signal) {
        return new Promise((resolve, reject) => {
            signal?.addEventListener('abort', () => reject(new Error('aborted')), {once: true});
        });
    }
    client.runInNewContext({
        document, window: {addEventListener() {}}, location: {hash: ''},
        AbortController, URL: {createObjectURL() { throw new Error('Unexpected frame'); }},
        Option: function() {},
        setTimeout(fn, delay) { timers.set(++next, {fn, at: time + delay}); return next; },
        clearTimeout(id) { timers.delete(id); },
        async fetch(url, {signal} = {}) {
            calls.push([url, time]);
            if (url === '/session') {
                sessions++;
                if (sessions === 1) return {ok: true, status: 200, json: async () => ({
                    remembered: true, generation: 1, display: 0, control: false, displays: ['Mock']
                })};
                if (sessions === 2) return stalled(signal);
                return {ok: false, status: 401};
            }
            assert.equal(url, '/frame');
            if (stallInBody) return {
                status: 200, ok: true, headers: {get: () => '1'}, blob: () => stalled(signal)
            };
            return stalled(signal);
        }
    });
    async function advance(target) {
        await drain();
        for (;;) {
            const nextDue = [...timers].sort((a, b) => a[1].at - b[1].at)[0];
            if (!nextDue || nextDue[1].at > target) break;
            const [id, {fn, at}] = nextDue;
            time = at;
            timers.delete(id);
            fn();
            await drain();
        }
        time = target;
    }
    await advance(7999);
    assert.deepEqual(calls, [['/session', 0], ['/frame', 0]]);
    await advance(8000);
    assert.equal(nodes.get('main').dataset.state, 'reconnecting',
        'stalled frame must leave the viewing state by its deadline');
    if (pauseHidden) {
        await advance(9000);
        document.hidden = true;
        listeners.get('visibilitychange')();
        await advance(60000);
        assert.deepEqual(calls, [['/session', 0], ['/frame', 0]],
            'no retry polling while the mobile tab is hidden');
        document.hidden = false;
        listeners.get('visibilitychange')();
        await advance(63999);
        assert.equal(sessions, 1, 'keep bounded reconnect backoff after showing the tab');
        await advance(64000);
        assert.equal(sessions, 2);
        await advance(79999);
        assert.equal(sessions, 2);
        await advance(80000);
        assert.equal(sessions, 3);
        assert.equal(nodes.get('main').dataset.state, 'error', 'revocation permanently stops retries');
        await advance(120000);
        assert.deepEqual(calls, [['/session', 0], ['/frame', 0], ['/session', 64000], ['/session', 80000]]);
        assert.equal(timers.size, 0);
        return;
    }
    await advance(9999);
    assert.equal(sessions, 1, 'keep the backoff before reconnecting');
    await advance(10000);
    assert.equal(sessions, 2);
    await advance(21999);
    assert.equal(sessions, 2, 'hung session waits for its deadline and backoff');
    await advance(22000);
    assert.equal(sessions, 3);
    assert.equal(nodes.get('main').dataset.state, 'error', 'revocation is not retried');
    await advance(60000);
    assert.deepEqual(calls, [['/session', 0], ['/frame', 0], ['/session', 10000], ['/session', 22000]]);
    assert.equal(timers.size, 0);
}

async function imeScenario() {
    const nodes = new Map(), timers = new Map(), textCalls = [];
    let next = 0, answerText;
    const element = () => ({
        children: new Map(), listeners: new Map(), dataset: {}, value: '',
        classList: {toggle() {}},
        querySelector(key) {
            if (!this.children.has(key)) this.children.set(key, element());
            return this.children.get(key);
        },
        querySelectorAll: () => [],
        addEventListener(name, handler) { this.listeners.set(name, handler); },
        replaceChildren() {}, removeAttribute(key) { delete this[key]; }
    });
    const document = {hidden: false, addEventListener() {}, querySelectorAll: () => [],
        querySelector(key) {
            if (!nodes.has(key)) nodes.set(key, element());
            return nodes.get(key);
        }};
    const runEvent = (target, name, props = {}) => {
        let prevented = false;
        const result = target.listeners.get(name)({
            ...props, preventDefault() { prevented = true; }
        });
        return {result, prevented};
    };
    client.runInNewContext({
        document, window: {addEventListener() {}}, location: {hash: ''},
        AbortController, TextEncoder, URL: {createObjectURL: () => 'blob:mock', revokeObjectURL() {}},
        Image: class {async decode() {}}, Option: function() {},
        setTimeout(fn, delay) { timers.set(++next, {fn, delay}); return next; },
        clearTimeout(id) { timers.delete(id); },
        async fetch(url, options = {}) {
            if (url === '/session') return {ok: true, status: 200, json: async () => ({
                remembered: true, generation: 3, display: 0, control: true, displays: ['Mock']
            })};
            if (url === '/frame') return {ok: true, status: 200,
                headers: {get: name => name === 'X-Remote-Generation' ? '3' : '1'},
                blob: async () => ({})};
            assert.equal(url, '/text');
            assert.equal(options.method, 'POST');
            assert.equal(options.headers['X-Remote-Generation'], '3');
            textCalls.push(Buffer.from(options.body).toString('utf8'));
            return new Promise(resolve => { answerText = resolve; });
        }
    });
    await drain();
    const typing = nodes.get('#typing'), field = typing.querySelector('input');
    field.value = '未描画';
    await runEvent(typing, 'submit').result;
    assert.equal(textCalls.length, 0, 'input waits for an authorized rendered frame');
    const scheduled = [...timers].find(([, item]) => item.delay === 0);
    assert.ok(scheduled, 'first frame scheduled');
    timers.delete(scheduled[0]); scheduled[1].fn(); await drain();
    assert.equal(nodes.get('main').dataset.state, 'online');
    field.value = '変換中';
    runEvent(field, 'compositionstart');
    assert.equal(runEvent(field, 'keydown', {key: 'Enter'}).prevented, true);
    assert.equal(runEvent(typing, 'submit').prevented, true);
    assert.equal(textCalls.length, 0, 'composition never sends text');
    runEvent(field, 'compositionend');
    assert.equal(runEvent(field, 'keydown', {key: 'Enter', isComposing: true}).prevented, true);
    assert.equal(runEvent(field, 'keydown', {key: 'Enter', keyCode: 229}).prevented, true);
    assert.equal(runEvent(field, 'keydown', {key: 'Enter'}).prevented, false);
    field.value = '京都・合奏🎺';
    const failed = runEvent(typing, 'submit').result;
    assert.deepEqual(textCalls, ['京都・合奏🎺']);
    answerText({ok: false, status: 503}); await failed;
    assert.equal(field.value, '京都・合奏🎺', 'failed request preserves text');
    assert.equal(textCalls.length, 1, 'no automatic retry for text');
    const retry = runEvent(typing, 'submit').result;
    await runEvent(typing, 'submit').result;
    assert.deepEqual(textCalls, ['京都・合奏🎺', '京都・合奏🎺'], 'one in-flight submission');
    field.value = '次の文章';
    answerText({ok: true, status: 200}); await retry;
    assert.equal(field.value, '次の文章', 'editing during a send preserves the new text');
    const success = runEvent(typing, 'submit').result;
    answerText({ok: true, status: 200}); await success;
    assert.deepEqual(textCalls, ['京都・合奏🎺', '京都・合奏🎺', '次の文章']);
    assert.equal(field.value, '', 'successful send clears the unchanged text');
}

(async () => {
    await scenario(false);
    await scenario(true);
    await scenario(false, true);
    await imeScenario();
    console.log('PASS stalled frame headers/body, stalled session, backoff, and stop after revocation; hidden-tab polling pause/resume; IME composition, failed and duplicate submissions, editing during send');
})().catch(error => { console.error(error); process.exitCode = 1; });

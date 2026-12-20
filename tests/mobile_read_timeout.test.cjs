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

async function scenario(stallInBody) {
    const nodes = new Map(), timers = new Map(), calls = [];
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
        hidden: false, addEventListener() {}, querySelectorAll: () => [],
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

(async () => {
    await scenario(false);
    await scenario(true);
    console.log('PASS stalled frame headers/body, stalled session, backoff, and stop after revocation');
})().catch(error => { console.error(error); process.exitCode = 1; });

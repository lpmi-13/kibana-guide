// Every run shares one Elasticsearch, and the ES|QL editor suggests every source in it: typing `FROM lab`
// listed other runs' lab-run-<id> indices beside the learner's own. kibana-bootstrap.js keeps only the
// data the page's run owns in the editor's source lists. Run with: node --test kibana-coach/test/*.test.mjs
import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const bootstrap = fs.readFileSync(new URL('../src/kibana-bootstrap.js', import.meta.url), 'utf8');
const own = '64daadb46de4';
const other = '091cb37a3ec7';

// Kibana 9.5.2's answer to GET /internal/esql/autocomplete/sources/local, with two runs' data in it.
const sources = [
  {name: `lab-run-${own}`, type: 'Index', hidden: false},
  {name: `lab-run-${other}`, type: 'Alias', hidden: false},
  {name: 'lab-run-5a81deee21fe', type: 'Index', hidden: false},
  {name: 'microservices-2026.12.07.13', type: 'Index', hidden: false},
  {name: `traces-apm.lab-run-${own}`, type: 'Index', hidden: false},
  {name: `logs-apm.lab-run-${other}`, type: 'Index', hidden: false},
  {name: `metrics-system.cpu-lab${own}`, type: 'Data stream', hidden: false},
  {name: `metrics-system.cpu-lab${other}`, type: 'Data stream', hidden: false},
  {name: '.kibana_analytics', type: 'Index', hidden: true},
];

// The bootstrap as the gateway injects it, on a page at `pathname`, over a fetch that answers `body`.
function loadBootstrap(pathname, body) {
  const requested = [];
  const nativeFetch = async input => {
    requested.push(typeof input === 'string' ? input : input.url);
    return new Response(JSON.stringify(body), {status: 200, headers: {'content-type': 'application/json', 'content-length': '999'}});
  };
  const element = () => ({append() {}, setAttribute() {}, querySelectorAll: () => [], style: {}});
  const storage = () => {
    const items = new Map();
    return {getItem: key => items.get(key) ?? null, setItem: (key, value) => items.set(key, String(value)), removeItem: key => items.delete(key)};
  };
  const context = {
    fetch: nativeFetch,
    Response, Headers, URL, URLSearchParams,
    location: {pathname, href: `http://localhost:5601${pathname}#/`, origin: 'http://localhost:5601'},
    history: {replaceState() {}, state: null},
    document: {currentScript: null, head: element(), body: null, createElement: element, addEventListener() {}, querySelector: () => null},
    MutationObserver: class { observe() {} },
    Storage: class {},
    localStorage: storage(),
    sessionStorage: storage(),
    addEventListener() {},
  };
  context.window = context;
  vm.runInNewContext(bootstrap, context);
  return {fetch: (...args) => context.fetch(...args), requested};
}

const names = list => list.map(item => item.name);

test('the ES|QL editor is offered only the data of the run whose Space the page is in', async () => {
  const page = loadBootstrap(`/s/lab-${own}/app/discover`, sources);
  const response = await page.fetch(`/s/lab-${own}/internal/esql/autocomplete/sources/local`);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('content-type'), 'application/json');
  assert.equal(response.headers.get('content-length'), null);
  assert.deepEqual(names(await response.json()), [`lab-run-${own}`, `traces-apm.lab-run-${own}`, `metrics-system.cpu-lab${own}`]);
});

test('time series and lookup source lists are kept to the run too', async () => {
  const body = {indices: [{name: `metrics-system.cpu-lab${own}`, mode: 'time_series', aliases: []}, {name: `metrics-system.cpu-lab${other}`, mode: 'time_series', aliases: []}]};
  const page = loadBootstrap(`/s/lab-${own}/app/discover`, body);
  const response = await page.fetch(new Request(`http://localhost:5601/s/lab-${own}/internal/esql/autocomplete/timeseries/indices`));
  assert.deepEqual(names((await response.json()).indices), [`metrics-system.cpu-lab${own}`]);
});

test('other requests and pages outside a run are left alone', async () => {
  const inRun = loadBootstrap(`/s/lab-${own}/app/discover`, sources);
  assert.deepEqual(names(await (await inRun.fetch(`/s/lab-${own}/internal/esql/get_timefield`)).json()), names(sources));
  const outside = loadBootstrap('/app/discover', sources);
  assert.deepEqual(names(await (await outside.fetch('/internal/esql/autocomplete/sources/local')).json()), names(sources));
});

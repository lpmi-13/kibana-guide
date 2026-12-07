// The coach edits an ES|QL query the way a person does: it keeps what the editor already holds of the
// query and types the rest. Discover writes `FROM lab-run-<id>` on the switch to ES|QL, so the pipeline
// goes on from it instead of retyping the index name, and a step that changes only the SORT retypes only
// the SORT. Run with: node --test kibana-coach/test/*.test.mjs
import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const source = fs.readFileSync(new URL('../src/kibana-adapter.js', import.meta.url), 'utf8');
const {KibanaAdapter} = new Function('location', `${source}\nreturn {KibanaAdapter};`)({pathname: '/', hash: ''});
const kept = (shown, target) => target.slice(0, KibanaAdapter.keptQueryStart(shown, target));

const from = 'FROM lab-run-dc826f113534';
const ranked = `${from} | STATS total = COUNT(*) BY url.path | SORT total DESC | LIMIT 10`;

test('the pipeline goes on from the FROM line Discover wrote', () => {
  assert.equal(kept(from, ranked), from);
  // Monaco wraps a long line, and shows a non-breaking space for a space.
  assert.equal(kept('FROM lab-run-dc826f113534 | STATS total\n= COUNT(*)', ranked), `${from} | STATS total = COUNT(*)`);
});

test('a changed clause is retyped from its pipe', () => {
  const reSorted = `${from} | STATS total = COUNT(*) BY url.path | SORT url.path | LIMIT 10`;
  assert.equal(kept(ranked, reSorted), `${from} | STATS total = COUNT(*) BY url.path | `);
  assert.equal(kept(`${from} | STATS c = COUNT(*)`, ranked), `${from} | `);
});

test('anything else is typed whole', () => {
  assert.equal(kept('', ranked), '');
  assert.equal(kept('FROM lab-run-000000000001', ranked), '');
  assert.equal(kept(ranked, from), '');
  assert.equal(kept(from, `${from}\n| LIMIT 10`), '');
  assert.equal(kept(ranked, ranked), ranked);
});

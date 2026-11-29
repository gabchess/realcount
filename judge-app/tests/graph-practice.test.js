import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import init from '@relate/relate-wasm';
import reconstructGraph from '../src/graph/reconstructGraph.js';
import execute from '../src/graph/execute.js';
import { readAccount, readGroup, readPair } from '../src/graph/queries.js';
import createPractice from '../src/review/practice.js';

await init({ module_or_path: await readFile(new URL('../node_modules/@relate/relate-wasm/relate_bg.wasm', import.meta.url)) });
const bytes = await readFile(new URL('../public/graph-fixture.json', import.meta.url));
assert.equal(createHash('sha256').update(bytes).digest('hex'), '935e1d951474fdb2b414510160819b9a3c569f3f43a2303ef44703528a4c6ffc');
const source = JSON.parse(bytes).results;
const { db, identityMap } = reconstructGraph(source);
const follows = () => execute(db, 'MATCH (a)-[r:FOLLOWS]->(b) RETURN elementId(r) AS id, elementId(a) AS source, elementId(b) AS target, properties(r) AS properties ORDER BY id LIMIT 10000');

test('full fixture reconstructs identities, floats and expected analysis', () => {
  assert.equal(identityMap.size, source.nodes.length);
  assert.equal(execute(db, 'MATCH (:Account)-[r:FOLLOWS]->(:Me) RETURN count(r) AS n')[0].n, 2000);
  assert.deepEqual(execute(db, 'MATCH (a:Account)-[:FOLLOWS]->(:Me) RETURN a.tier AS tier, count(*) AS n ORDER BY tier'), [
    {tier:'dormant',n:300}, {tier:'healthy',n:1366}, {tier:'low_signal',n:160}, {tier:'protected',n:100}, {tier:'ring',n:74},
  ]);
  const edgeTypes = execute(db, 'CALL db.schema.relTypeProperties()');
  assert.ok(edgeTypes.some(row => row.propertyType === 'FLOAT NOT NULL' || row.propertyTypes?.includes('FLOAT')) || JSON.stringify(edgeTypes).includes('FLOAT'));
});

test('protected example has four points, four live receipts and shared pair paths', () => {
  const account = readAccount(db, 'synthetic-0461');
  assert.equal(account.score, 4);
  assert.equal(account.protected, false);
  assert.equal(account.reviewProtected, true);
  assert.equal(account.engagements.length, 4);
  assert.deepEqual(account.engagements.map(e => [e.owner,e.post,e.at]), [
    ['synthetic-me','synthetic-post-1','2026-11-28T11:00:00Z'],
    ['synthetic-me','synthetic-post-2','2026-11-28T10:00:00Z'],
    ['synthetic-me','synthetic-post-3','2026-11-28T09:00:00Z'],
    ['synthetic-me','synthetic-post-4','2026-11-28T08:00:00Z'],
  ]);
  assert.equal(readGroup(db, account.groups[0].id).members.length, 40);
  assert.equal(readPair(db, account.id, account.peers[0].id).length, 4);
});

test('account review eligibility matches the live practice producer', () => {
  const state = createPractice(db);
  for (const [id, expected] of [['synthetic-0001', true], ['synthetic-0635', false], ['synthetic-0461', false]]) {
    const account = readAccount(db, id);
    const plan = state.plan({ accountId: id });
    assert.equal(account.reviewEligible, expected, id);
    assert.equal(plan.rows.some((row) => row.id === id && row.eligible), expected, id);
    if (expected) assert.deepEqual(state.approve({ token: plan.token, ids: [id] }), { approved: [id] });
    else assert.throws(() => state.approve({ token: plan.token, ids: [id] }), /Select distinct eligible/);
  }
  execute(db, "MATCH (a:Account {id:'synthetic-0001'}) SET a.tier='healthy'");
  try { assert.equal(readAccount(db, 'synthetic-0001').reviewEligible, false); }
  finally { execute(db, "MATCH (a:Account {id:'synthetic-0001'}) SET a.tier='dormant'"); }
});

test('approval is explicit, page-bound, protected-safe and single-use', () => {
  const state = createPractice(db);
  const plan = state.plan();
  assert.ok(plan.rows.every(row => row.status === 'unselected'));
  assert.equal(plan.pending, 0);
  assert.throws(() => state.simulate({token:plan.token}), /Approve an account/);
  for (const ids of [[], ['synthetic-0461'], ['synthetic-9999'], ['synthetic-0001','synthetic-0001'], ['synthetic-0006']]) {
    assert.throws(() => state.approve({token:plan.token,ids}), /Select distinct eligible/);
  }
  const original = follows();
  assert.deepEqual(state.approve({token:plan.token,ids:['synthetic-0001']}), {approved:['synthetic-0001']});
  assert.throws(() => state.approve({token:plan.token,ids:['synthetic-0002']}), /review changed/);
  const approved = state.plan();
  assert.equal(approved.pending, 1);
  assert.deepEqual(state.simulate({token:approved.token}), {simulated:1,realRemovals:0,followEdgesUnchanged:true});
  const completed = state.plan();
  assert.equal(completed.history[0].id, 'synthetic-0001');
  assert.deepEqual(completed.history[0].steps.map(s=>s.kind), ['simulated_block','simulated_unblock']);
  assert.throws(() => state.simulate({token:completed.token}), /Approve an account/);
  assert.deepEqual(follows(), original);
  assert.equal(createPractice(db).plan().history.length, 0);
});

test('fresh eligibility is checked at approval and practice boundaries', () => {
  const state = createPractice(db);
  const plan = state.plan({accountId:'synthetic-0001'});
  execute(db, "MATCH (a:Account {id:'synthetic-0001'}) SET a.tier='protected'");
  assert.throws(() => state.approve({token:plan.token,ids:['synthetic-0001']}), /Protected accounts/);
  execute(db, "MATCH (a:Account {id:'synthetic-0001'}) SET a.tier='dormant'");
  state.approve({token:plan.token,ids:['synthetic-0001']});
  const approved = state.plan();
  execute(db, "MATCH (a:Account {id:'synthetic-0001'}) SET a.tier='protected'");
  assert.throws(() => state.simulate({token:approved.token}), /evidence changed/);
  execute(db, "MATCH (a:Account {id:'synthetic-0001'}) SET a.tier='dormant'");
});

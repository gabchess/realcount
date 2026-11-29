import execute from '../graph/execute.js';
import { currentAccount, protectedAccount } from '../graph/queries.js';

export default function createPractice(db) {
  const decisions = new Map();
  const plans = new Map();
  let revision = 0;
  const pageSize = 5;
  const followState = () => JSON.stringify(execute(db, 'MATCH (a)-[r:FOLLOWS]->(b) RETURN elementId(r) AS id, elementId(a) AS source, elementId(b) AS target, properties(r) AS properties ORDER BY id LIMIT 10000'));
  const originalFollows = followState();
  const isEligible = (id) => { const account = currentAccount(db, id); return account && ['dormant', 'low_signal', 'ring'].includes(account.tier) && !protectedAccount(db, id); };
  function checkToken(token) { const plan = plans.get(token); if (!plan || plan.revision !== revision) throw new Error('The review changed. Reload it and select the accounts again.'); return plan; }
  return {
    plan({ offset = 0, accountId = '' } = {}) {
      if (!Number.isInteger(offset) || offset < 0 || typeof accountId !== 'string' || accountId.length > 100) throw new Error('Choose a valid review page or account ID.');
      const rows = execute(db, "MATCH (a:Account)-[:FOLLOWS]->(:Me) WITH DISTINCT a WHERE a.tier <> 'healthy' AND ($accountId='' OR a.id=$accountId) RETURN a.id AS id, a.username AS username, a.tier AS tier, a.score AS score, EXISTS { MATCH (a)-[:PROTECTED_BY]->() } AS hasProtection ORDER BY hasProtection, id", { accountId });
      const page = rows.slice(offset, offset + pageSize).map((row) => ({ ...row, eligible: ['dormant', 'low_signal', 'ring'].includes(row.tier) && !row.hasProtection, status: decisions.get(row.id)?.status || 'unselected' }));
      const token = crypto.randomUUID();
      plans.clear();
      plans.set(token, { revision, ids: new Set(page.filter((row) => row.eligible && row.status === 'unselected').map((row) => row.id)) });
      return { token, rows: page, total: rows.length, offset, pageSize, pending: [...decisions.values()].filter((row) => row.status === 'approved').length, history: [...decisions.values()], protected: execute(db, "MATCH (a:Account)-[:FOLLOWS]->(:Me) WHERE a.tier='protected' OR EXISTS { MATCH (a)-[:PROTECTED_BY]->() } RETURN count(DISTINCT a) AS n")[0].n };
    },
    approve({ ids, token }) {
      const plan = checkToken(token);
      if (!Array.isArray(ids) || !ids.length || ids.length > pageSize || new Set(ids).size !== ids.length || ids.some((id) => !plan.ids.has(id) || !isEligible(id) || decisions.has(id))) throw new Error('Select distinct eligible accounts from the current page. Protected accounts are excluded.');
      const at = new Date().toISOString();
      for (const id of ids) decisions.set(id, { id, approvedAt: at, status: 'approved', steps: [] });
      revision++;
      return { approved: [...ids] };
    },
    simulate({ token }) {
      checkToken(token);
      const pending = [...decisions.values()].filter((row) => row.status === 'approved');
      if (!pending.length) throw new Error('Approve an account before running practice.');
      if (pending.some((row) => !isEligible(row.id)) || followState() !== originalFollows) throw new Error('The evidence changed. Reset the demo before continuing.');
      const at = new Date().toISOString();
      for (const row of pending) decisions.set(row.id, { ...row, status: 'simulated', steps: [{ kind: 'simulated_block', at }, { kind: 'simulated_unblock', at }] });
      revision++;
      if (followState() !== originalFollows) throw new Error('The follow graph changed unexpectedly.');
      return { simulated: pending.length, realRemovals: 0, followEdgesUnchanged: true };
    },
  };
}

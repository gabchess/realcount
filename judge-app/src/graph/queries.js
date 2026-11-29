import execute from './execute.js';
import isReviewEligible from '../review/eligibility.js';

export const currentAccount = (db, id) => execute(db, 'MATCH (a:Account {id:$id})-[:FOLLOWS]->(:Me) RETURN DISTINCT properties(a) AS account', { id })[0]?.account;
export const protectedAccount = (db, id) => execute(db, 'MATCH (a:Account {id:$id})-[:PROTECTED_BY]->() RETURN count(*) AS n', { id })[0].n > 0;

export function readGroup(db, id) {
  const group = execute(db, 'MATCH (r:Ring {id:$id}) RETURN properties(r) AS group', { id })[0]?.group;
  if (!group) return null;
  const members = execute(db, 'MATCH (a:Account)-[:FOLLOWS]->(:Me) WITH DISTINCT a MATCH (a)-[:MEMBER_OF]->(:Ring {id:$id}) RETURN a.id AS id, a.username AS username, a.tier AS tier, a.score AS score ORDER BY id', { id });
  return { ...group, size: members.length, members, features: JSON.parse(group.support) };
}

export function readAccount(db, id) {
  const account = currentAccount(db, id);
  if (!account) return null;
  const protection = execute(db, 'MATCH (:Account {id:$id})-[e:PROTECTED_BY]->(r) RETURN properties(r) AS rule, properties(e) AS receipt', { id });
  const engagements = execute(db, 'MATCH (:Account {id:$id})-[e:ENGAGED]->(p:Post)<-[:AUTHORED]-(m:Me) RETURN DISTINCT e.kind AS kind, e.at AS at, p.id AS post, m.id AS owner ORDER BY at DESC, post', { id });
  return { ...account, reviewEligible: isReviewEligible(account, protection.length > 0), reviewProtected: account.tier === 'protected' || protection.length > 0, protection, engagements,
    flags: execute(db, 'MATCH (:Account {id:$id})-[e:FLAGGED]->(s:Signal) RETURN s.code AS code, s.label AS label, e.weight AS weight, e.evidence AS evidence ORDER BY weight DESC, code', { id }),
    groups: execute(db, 'MATCH (:Account {id:$id})-[:MEMBER_OF]->(r:Ring) RETURN r.id AS id, r.size AS size ORDER BY size DESC, id', { id }),
    peers: execute(db, 'MATCH (:Account {id:$id})-[:LOOKS_LIKE]-(p:Account) RETURN DISTINCT p.id AS id, p.username AS username ORDER BY id', { id }),
  };
}

export function readPair(db, id, peer) {
  const pair = execute(db, 'MATCH (:Account {id:$id})-[e:LOOKS_LIKE]-(:Account {id:$peer}) RETURN e.shared AS shared LIMIT 1', { id, peer });
  if (!pair.length) return [];
  const observed = execute(db, "MATCH (:Account {id:$id})-[a]->(f)<-[b]-(:Account {id:$peer}) WHERE type(a)=type(b) AND type(a) IN ['HAS_AVATAR','CREATED_IN','ARRIVED_IN','HANDLE_SHAPE','BIO_TEMPLATE'] RETURN DISTINCT type(a) AS relation, properties(f) AS feature", { id, peer });
  return JSON.parse(pair[0].shared).filter((item) => observed.some((row) => row.relation === item.relation && row.feature[item.key] === item.value));
}

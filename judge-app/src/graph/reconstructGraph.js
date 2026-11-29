import { RelateDb } from '@relate/relate-wasm';
import execute from './execute.js';

const quote = (value) => '`' + value.replaceAll('`', '``') + '`';
function grouped(items, key) {
  const groups = new Map();
  for (const item of items) { const name = key(item); if (!groups.has(name)) groups.set(name, []); groups.get(name).push(item); }
  return groups;
}

export default function reconstructGraph(source, progress = () => {}) {
  const db = new RelateDb();
  const total = source.nodes.length + source.relationships.length;
  let completed = 0;
  execute(db, 'CREATE INDEX import_source FOR (n:__Import) ON (n.__source_id)');
  for (const [labelsKey, nodes] of grouped(source.nodes, (node) => JSON.stringify(node.labels))) {
    const labels = JSON.parse(labelsKey);
    const casts = source.node_types.filter((type) => JSON.stringify(type.labels) === labelsKey && type.type === 'FLOAT NOT NULL').map((type) => ` SET n.${quote(type.key)} = toFloat(n.${quote(type.key)})`).join('');
    const query = `UNWIND $rows AS row CREATE (n:__Import:${labels.map(quote).join(':')}) SET n = row.properties SET n.__source_id = row.source_id${casts}`;
    for (let i = 0; i < nodes.length; i += 250) { const rows = nodes.slice(i, i + 250); execute(db, query, { rows }); completed += rows.length; progress('Reading the demo graph', completed / total); }
  }
  for (const [type, relationships] of grouped(source.relationships, (edge) => edge.type)) {
    const casts = source.rel_types.filter((row) => row.relation === type && row.type === 'FLOAT NOT NULL').map((row) => ` SET r.${quote(row.key)} = toFloat(r.${quote(row.key)})`).join('');
    const query = `UNWIND $rows AS row MATCH (a:__Import {__source_id:row.start}), (b:__Import {__source_id:row.end}) CREATE (a)-[r:${quote(type)}]->(b) SET r = row.properties${casts}`;
    for (let i = 0; i < relationships.length; i += 500) { const rows = relationships.slice(i, i + 500); execute(db, query, { rows }); completed += rows.length; progress('Reading the demo graph', completed / total); }
  }
  const sourceElements = new Map(source.nodes.map((node) => [node.source_id, node.source_element_id]));
  const identityMap = new Map(execute(db, 'MATCH (n) RETURN n.__source_id AS source_id, elementId(n) AS current_id LIMIT 20000').map((row) => [sourceElements.get(row.source_id), row.current_id]));
  execute(db, 'DROP INDEX import_source');
  execute(db, 'MATCH (n:__Import) REMOVE n:__Import,n.__source_id');
  execute(db, 'CREATE CONSTRAINT account_id FOR (a:Account) REQUIRE a.id IS UNIQUE');
  execute(db, 'CREATE FULLTEXT INDEX realcount_bio_text FOR (a:Account) ON EACH [a.bio]');
  if (execute(db, 'MATCH (n) RETURN count(n) AS n')[0].n !== source.nodes.length || execute(db, 'MATCH ()-[r]->() RETURN count(r) AS n')[0].n !== source.relationships.length) throw new Error('The graph could not be reconstructed completely.');
  return { db, identityMap };
}

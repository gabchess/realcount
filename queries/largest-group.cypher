MATCH (a:Account)-[:FOLLOWS]->(:Me {id: 'synthetic-me'})
MATCH (a)-[:MEMBER_OF {managed_by: 'realcount.clustering', analysis_version: 'shared-neighbors-blocks-v1'}]
      ->(r:Ring {managed_by: 'realcount.clustering', analysis_version: 'shared-neighbors-blocks-v1'})
WITH r, count(DISTINCT a) AS members
WHERE members = r.size
RETURN r.id AS group_id, members, r.pair_count AS qualifying_pairs, r.support AS shared_features
ORDER BY members DESC, group_id LIMIT 1

MATCH (a:Account)-[:FOLLOWS]->(:Me {id: 'synthetic-me'})
MATCH (a)-[:MEMBER_OF {managed_by: 'realcount.clustering', analysis_version: 'shared-neighbors-blocks-v1'}]
      ->(r:Ring {id: $group_id, managed_by: 'realcount.clustering', analysis_version: 'shared-neighbors-blocks-v1'})
RETURN DISTINCT r.id AS group_id, a.id AS account_id
ORDER BY account_id LIMIT 5

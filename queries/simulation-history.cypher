MATCH (d:Decision {managed_by: 'realcount.review.v1', mode: 'dry-run', by: 'user', owner_id: 'synthetic-me'})
      -[:APPROVES {managed_by: 'realcount.review.v1'}]
      ->(a:Action {managed_by: 'realcount.review.v1', mode: 'dry-run', kind: 'soft_block'})
      -[:TARGETS {managed_by: 'realcount.review.v1'}]->(target:Account)
WHERE d.id = a.decision_id AND d.target_id = a.target_id AND d.target_node = elementId(target)
RETURN a.step AS step, a.status AS status, count(DISTINCT a) AS steps
ORDER BY step, status LIMIT 6

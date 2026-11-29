MATCH (a:Account {id: $account_id, analysis_owner: 'realcount.signals', analysis_version: 'follower-tiers-v2'})
      -[:FOLLOWS]->(:Me {id: 'synthetic-me'})
MATCH (a)-[flag:FLAGGED {managed_by: 'realcount.signals'}]->(s:Signal {managed_by: 'realcount.signals'})
RETURN DISTINCT a.id AS account_id, a.tier AS tier, a.score AS profile_score,
       s.code AS signal, flag.weight AS weight, flag.evidence AS observation
ORDER BY signal LIMIT 9

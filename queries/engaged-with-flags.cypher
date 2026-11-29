MATCH (a:Account {tier: 'protected', analysis_owner: 'realcount.signals', analysis_version: 'follower-tiers-v2'})
      -[:FOLLOWS]->(:Me {id: 'synthetic-me'})
WHERE EXISTS {
    MATCH (a)-[:FLAGGED {managed_by: 'realcount.signals'}]->(:Signal {managed_by: 'realcount.signals'})
}
MATCH (a)-[why:PROTECTED_BY {managed_by: 'realcount.protection', analysis_version: 'graph-protection-v2'}]
      ->(rule:Rule {code: 'engaged', managed_by: 'realcount.protection', analysis_version: 'graph-protection-v2'})
RETURN DISTINCT a.id AS account_id, a.tier AS tier, rule.code AS reason, why.evidence AS observations
ORDER BY account_id LIMIT 5

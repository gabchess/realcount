MATCH (a:Account {analysis_owner: 'realcount.signals', analysis_version: 'follower-tiers-v2'})
      -[:FOLLOWS]->(:Me {id: 'synthetic-me'})
RETURN a.tier AS tier, count(DISTINCT a) AS followers,
       count(DISTINCT CASE WHEN a.activity_status = 'unknown' THEN a END) AS unknown_activity
ORDER BY tier LIMIT 5

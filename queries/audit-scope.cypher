MATCH (d:DemoMeta {id: 'realcount.synthetic.v1', synthetic: true})
MATCH (s:AnalysisMeta {id: 'realcount.signals', version: 'follower-tiers-v2'})
WHERE s.as_of = d.reference_time
MATCH (me:Me {id: 'synthetic-me'})
OPTIONAL MATCH (a:Account)-[:FOLLOWS]->(me)
RETURN d.provenance AS source, d.reference_time AS audit_time, me.id AS owner_id,
       count(DISTINCT a) AS observed_followers, s.denominator AS scoring_denominator
LIMIT 1

MATCH (a:Account)-[:FOLLOWS]->(:Me {id: 'synthetic-me'})
MATCH (a)-[m:BIO_TEMPLATE {managed_by: 'realcount.bios', analysis_version: 'token-bigrams-minhash-v1'}]
      ->(t:Template {managed_by: 'realcount.bios', analysis_version: 'token-bigrams-minhash-v1'})
RETURN DISTINCT t.id AS template_id, a.id AS account_id, m.normalized AS normalized_bio,
       t.intersection AS shared_pairs, t.union AS distinct_pairs, t.min_similarity AS similarity
ORDER BY template_id, account_id LIMIT 5

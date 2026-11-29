MATCH (b:BioAnalysis {managed_by: 'realcount.bios', version: 'token-bigrams-minhash-v1'})
RETURN b.denominator AS followers, b.coverage AS coverage,
       b.template_count AS templates, b.membership_count AS memberships
LIMIT 1

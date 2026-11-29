# Six answers from the bundled graph

On 2026-11-29 UTC, an agent queried a byte-for-byte copy of the bundled demo through Relate MCP 1.4.0 over stdio. The file's SHA-256 was `50eb8d7f8b9ef25f69b2f1e48870275188b3e3d246a4d3fd75615ba0725f3695`. All answers below describe `realcount.synthetic.v1` at its audit reference time, **2026-11-28 12:00 UTC**. [Run the questions](../prompts/agent.md)

### How many followers did the audit score?

There were 2,000 distinct `Account` nodes with a `FOLLOWS` edge to `synthetic-me`, matching the scoring denominator. The final tiers counted 1,366 healthy, 300 dormant, 160 low-signal, 100 protected and 74 in the ring tier. All 20 followers with unknown activity fell in the low-signal tier. Their activity could not be determined from the observations. [Audit scope](../queries/audit-scope.cypher) and [tier counts](../queries/tier-counts.cypher)

### What connects the largest look-alike group?

Group `ring-0108e7678b5d8b2e58b5cbd0529289ab1c02dfa2eafd166f10d8777a448f9eb2` had 40 current members and 780 qualifying pairs. Each pair shared the default avatar hash, the digit-handle pattern, the creation cohort for the week of October 5 and the synthetic observation bucket `synthetic-wave-avatar_group`. The first five `MEMBER_OF` rows by account ID ran from `synthetic-0461` through `synthetic-0465`. These computed links describe resemblance. [Largest group](../queries/largest-group.cypher) and [member sample](../queries/group-members.cypher)

### Why did synthetic-0461 score four points?

Four `FLAGGED` edges each contributed one point. The follower had a default avatar and an empty bio. Its handle, `synthetic00000461`, matched the digit pattern. It followed 3,587 accounts and had five followers, a ratio of 717.4. The `ring_member` flag added zero. Its final tier was `protected`. [Account flags](../queries/account-flags.cypher)

### Which flagged followers had engagement protection?

The five returned IDs were `synthetic-0461` through `synthetic-0465`. Each had a `PROTECTED_BY` edge to the `engaged` rule. Its receipts traced `(Account)-[:ENGAGED]->(Post)<-[:AUTHORED]-(Me)` to owner `synthetic-me`. Each follower liked `synthetic-post-4` at 08:00 UTC, reposted `synthetic-post-3` at 09:00, replied to `synthetic-post-2` at 10:00 and liked `synthetic-post-1` at 11:00 on November 28. [Engagement receipts](../queries/engaged-with-flags.cypher)

### What shared wording did the bio analysis find?

Of 2,000 followers, 1,800 had eligible bios and 200 had empty bios. The analysis found one template with 25 memberships. For example, `synthetic-0501` linked via `BIO_TEMPLATE` to `bio-96643761a79fff9f14a8ab802592fe0fbf73ee8f08599edb6362219a6f1475b6`. Its normalized text was “synthetic promo fixture crypto giveaway no real offer”. All seven distinct adjacent word pairs matched, giving a similarity of 1.0. The match describes shared wording. [Bio coverage](../queries/bio-coverage.cypher) and [matched bios](../queries/bio-matches.cypher)

### What simulation steps did the snapshot record?

The query returned zero rows for `(Decision)-[:APPROVES]->(Action)-[:TARGETS]->(Account)` in dry-run mode. This copy contains no matching local simulation steps. The graph supplies no permission to take action on X. [Simulation history](../queries/simulation-history.cypher)

# Follower evidence

Each current `Account` follows the owner, `Me`. A `FLAGGED` link from that account to a `Signal` records the observed value and its weight. From the same account, follow `PROTECTED_BY` to read the rule that protects it. The [walkthrough](demo-walkthrough.md) follows both paths for `synthetic-0461`.

## Fixture composition

The demo uses seed `20261128` and a fixed reference time of `2026-11-28T12:00:00Z`.

| Primary fixture | Accounts | Share |
| --- | ---: | ---: |
| Active | 1,460 | 73% |
| Dormant with an observed last post older than 90 days | 300 | 15% |
| Low-signal singles | 160 | 8% |
| Planted look-alike groups | 80 | 4% |
| Total | 2,000 | 100% |

The largest planted group contains 40 followers. The other two have 25 and 15 members. Active followers fill the remainder of the fixture.

Engagement overlaps these cohorts. Each of the 60 engaged accounts interacts with four synthetic creator posts. Five of those fans belong to the planted avatar group. The graph also has 20 mutuals and 12 verified fixtures. An allowlist includes 8 accounts.

Twenty low-signal singles have unknown last-post data. Their dates stay null. The generator records the planted groups in fixture properties. Group detection reads feature edges independently of those labels.

Ordinary fixtures have unique avatar and observation-bucket identifiers. Generic handles and ordinary bios have no shared `Pattern` or `Template` nodes. A `FollowWave` identifies a synthetic observation bucket. The previous snapshot contains 1,900 accounts, and the current snapshot contains all 2,000.

## Scoring rules

`follower-tiers-v2` assigns one point per profile signal. The threshold is 2 points across at least 2 distinct measured attributes. These are heuristic scores with no calibrated confidence or probability interpretation.

| Code | Report label | Observed rule | Attribute |
| --- | --- | --- | --- |
| `dormant_90d` | Last post older than 90 days | `last_post_at` is strictly older than 90 days | Activity |
| `never_posted` | Never posted | Integer `posts` equals zero | Activity |
| `default_avatar` | No profile photo | `default_avatar` is the boolean `true` | Avatar |
| `empty_bio` | Empty bio | String `bio` is blank after trimming whitespace | Bio |
| `spam_bio` | Promo-style bio | Case-insensitive whole phrase match for `giveaway`, `dm for promo`, `crypto signals` or `onlyfans` | Bio |
| `digit_handle` | Letters followed by 6+ digits | `username` matches `[A-Za-z]+[0-9]{6,}` in full | Handle |
| `follow_farm` | High following-to-follower ratio | `following > 2000` and `followers < 50`, or `following / followers > 40` | Follow counts |
| `brand_new` | Account younger than 30 days | Account age is at least zero and strictly less than 30 days | Creation date |
| `ring_member` | Part of a look-alike group | Membership in a computed group of at least five followers | Structure (zero points) |

Phrase matching records the literal bio and matching phrases. A match does not establish promotional intent or a policy violation. The structural flag records all computed group memberships and contributes zero points to the profile score.

The clock comes from `DemoMeta.reference_time`, which is `2026-11-28T12:00:00Z` in the default demo. There is no wall-clock fallback or date override. A post exactly 90 days old falls outside the dormant rule. An account stops qualifying as new at 30 days. Timestamps must include a timezone. Missing, malformed, future or pre-creation last-post dates mean unknown activity. An observed zero post count takes precedence over a last-post date, so these two activity signals never double-count.

Counts must be nonnegative integers. Missing counts, strings, booleans and fractional values do not qualify. With zero followers, the ratio is undefined and recorded as `null`. Only the separate `following > 2000` and `followers < 50` rule can fire in that case. Missing bios do not count as empty. Avatar status requires an observed boolean.

Tier precedence is:

1. Protected by graph evidence when any `PROTECTED_BY` edge exists, including an externally supplied reason.
2. Look-alike group when the follower belongs to a verified computed group. The JSON tier key is `ring`.
3. Low-signal when the profile score reaches 2 across at least 2 attributes.
4. Dormant when the only signal concerns activity.
5. Healthy / below threshold for the remaining accounts. This tier proves neither human identity nor activity.

Every flag gives a reason to inspect. No score grants permission to remove an account.

## Protection and explanations

`protect` checks current followers of the synthetic owner and records each qualifying reason separately. Protection keeps every flag and group path available for inspection.

| Rule | Qualifying evidence |
| --- | --- |
| Engaged | The follower's path to the owner must match `(:Account)-[e:ENGAGED]->(:Post)<-[:AUTHORED]-(:Me)` with `e.kind IN ['like', 'reply', 'repost']`. The event time must be a timezone-aware ISO datetime string at or before the audit time. Any post or follower creation timestamp must use the same format and fall at or before the event time. There is no recency cutoff. |
| Mutual | The owner has a reverse `FOLLOWS` edge to the current follower. |
| Verified | The observed `Account.verified` value is the boolean `true`. |
| Allowlist | An `Allowlist` node has an `INCLUDES` edge to the follower. |

Timestamps support up to six fractional digits in both the time and its UTC offset. Use a decimal point or comma before fractional seconds. A longer fraction disqualifies the observation. The explanation includes the timestamp that failed the check.

The `Account.protected` property describes a private profile. Fixture labels do not determine protection. Repeated observations of the same event collapse into one receipt. Distinct event times or posts retain their own receipts. An engagement with a different target appears under missing or invalid evidence. JSON preserves native Relate values such as dates and points in objects with `$relate` and `value` fields.

In the default demo, `synthetic-0461` has four profile flags and belongs to a 40-member group. Four interactions with the owner's posts put this follower in the Protected by graph evidence tier. An explanation lists every qualifying peer's shared features and reports missing or invalid observations. A missing path means the graph contains no qualifying observation for that rule.

## Bio evidence and search

`bios` compares the observed text of current followers. Unicode normalization uses NFKC before case folding. Numbers remain in the text. Bios need five words to qualify. Coverage counts empty, missing, invalid and short bios separately.

MinHash selects candidate texts by sampling adjacent word pairs. It can miss near matches. RealCount checks candidates with exact Jaccard similarity. Two variants qualify when they share at least 80% of their combined distinct word pairs.

A `Template` holds one repeated text or two qualifying variants. Follow a `BIO_TEMPLATE` edge to read that follower's normalized text. The template stores the shared and combined word-pair counts. A follower can match two templates whose other variants differ. Shared wording alone gives no evidence of identity or intent.

`search-bios` queries the local full-text index on `Account.bio`. Results show the original text of current followers, ranked by relevance. Account id breaks ties. The default limit is 10 and the maximum is 100. A search hit contributes no points to a profile score.

## Look-alike groups

Two current followers qualify as a pair when both link to the same feature node in at least two rows of this table.

| Relationship | Observed property |
| --- | --- |
| `HAS_AVATAR` | `Avatar.hash` |
| `CREATED_IN` | `Cohort.week` |
| `ARRIVED_IN` | `FollowWave.window` |
| `HANDLE_SHAPE` | `Pattern.regex_id` |
| `BIO_TEMPLATE` | `Template.id` for links and templates that `bios` computed and `cluster` verified against current follower bios |

Repeated links and multiple values in one row count as one family. A blank or missing identifier contributes no evidence. Each qualifying pair gets one `LOOKS_LIKE` edge, directed from the lower account id to the higher one. Its `shared` JSON lists the observed paths and values.

The algorithm splits the pair graph into biconnected blocks. Within each block of at least five followers, removing any one follower leaves the others connected. Each such block becomes a `Ring`. A single bridge edge cannot join two rings. A follower may belong to both blocks at their shared vertex. Separate connections can still place two populations in the same block, and a cycle can qualify with no direct link between most members. These groups describe observed similarities. Their structure alone cannot establish automation or a policy violation.

A ring id hashes the sorted member ids with the algorithm version. Strength is the mean number of shared feature families per internal pair. The per-feature counts show how many pairs share each value. A pair outside a ring retains its evidence.

In the dashboard, open a group member and choose a peer under **Compare shared evidence with**. Each arrow links a follower to one feature. The table above the graph lists the same values.

![Two synthetic followers linked to the same avatar, handle pattern, creation week and observation bucket](screenshots/pair-graph.png)

## Reading the report

The denominator is all distinct current accounts with a `FOLLOWS` edge to `Me`. Historical accounts remain in the graph but do not enter that denominator. Tiers are mutually exclusive. Signal counts overlap and their percentages must not be added.

The default demo reports 100 Protected by graph evidence (5%), 74 Look-alike group (3.7%), 160 Low-signal (8%), 300 Dormant (15%) and 1,366 Healthy / below threshold (68.3%). Unknown activity covers 20 followers (1%) and overlaps the tiers. Each nonempty group shows up to three examples, ordered by username and account id. Empty groups have no examples.

The default graph yields 1,185 qualifying pairs. The largest ring has 40 followers. The others have 25 and 15. Together they cover 80 distinct followers (4%), including six protected members. A follower in multiple rings counts once toward coverage.

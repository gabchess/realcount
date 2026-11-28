# RealCount

Inspect follower signals and supporting observations for 2,000 synthetic accounts in one local Relate file.

## Use case

RealCount is an audience review prototype for creators who want to inspect follower relationships. The offline demo scores observed profile fields and stores the reasons in a queryable graph. Its report shows percentages and examples, including accounts with unknown activity.

Run `demo` for a scored graph with look-alike groups. Use `report` to see which observations support a score or connect a group. Protection rules and X integration are future work. RealCount cannot remove followers.

## How it uses Relate

- Mode: single file.
- Why this mode: the committed demo can be opened locally without a database server or account.
- What the graph models: `Me` and `Account` nodes, follower edges, shared `Avatar` and `Cohort` features, synthetic `FollowWave` buckets, `Pattern` and `Template` fixtures, creator posts, engagement, an allowlist and two snapshots. Scoring adds eight `Signal` definitions, `FLAGGED` edges with weights and observed evidence, account scores and an `AnalysisMeta` record.

### Fixture composition

The seed is `20261128`; the reference time is frozen at `2026-11-28T12:00:00Z`.

| Primary fixture | Accounts | Share |
| --- | ---: | ---: |
| Active | 1,460 | 73% |
| Dormant with an observed last post older than 90 days | 300 | 15% |
| Low-signal singles | 160 | 8% |
| Planted look-alike groups, sized 40, 25 and 15 | 80 | 4% |
| Total | 2,000 | 100% |

The active cohort fills the remainder. Engagement overlaps these cohorts: 60 accounts each engage with four synthetic creator posts. Five of those fans belong to the planted avatar group. The graph also has 20 mutuals and 12 verified fixtures. An allowlist includes 8 accounts.

Twenty low-signal singles have unknown last-post data. Their dates stay null. The generator records the planted groups in fixture properties. Group detection reads feature edges independently of those labels. Protection rules remain uncomputed.

Ordinary fixtures have unique avatar and observation-bucket identifiers. Generic handles and ordinary bios have no shared `Pattern` or `Template` nodes. A `FollowWave` identifies a synthetic observation bucket. The previous snapshot contains 1,900 accounts, and the current snapshot contains all 2,000.

### Relate capabilities used

The application uses parameterized Cypher, batched writes in a transaction, a uniqueness constraint and read-only queries against a persisted `.rl` store. All application Cypher lives in `realcount/graph.py`. The generator and scorer are pure Python functions; `realcount/report.py` formats verified analysis.

### Scoring rules

`base-signals-v1` assigns one point per observed signal. The threshold is 2 points across at least 2 distinct measured attributes. These are transparent heuristic choices, with no calibrated confidence or probability interpretation.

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

Phrase matching records the literal bio and matching phrases. A match does not establish promotional intent or a policy violation. Shared bio templates and ring membership are not scored yet.

The clock comes from `DemoMeta.reference_time`, which is `2026-11-28T12:00:00Z` in the default demo. There is no wall-clock fallback or date override. Exactly 90 days is outside the dormant rule; exactly 30 days is outside the new-account rule. Timestamps must include a timezone. Missing, malformed, future or pre-creation last-post dates mean unknown activity. An observed zero post count takes precedence over a last-post date, so these two activity signals never double-count.

Counts must be nonnegative integers. Missing counts, strings, booleans and fractional values do not qualify. With zero followers the ratio is undefined, recorded as `null`; only the separate `following > 2000` and `followers < 50` rule can fire. Missing bios do not count as empty. Avatar status requires an observed boolean.

Tier precedence is:

1. Protected when a `PROTECTED_BY` edge already exists. The scorer preserves it and its evidence. It does not infer protection from fixture labels or from `protected`, which describes a private profile.
2. Low-signal when the score reaches 2 across at least 2 attributes.
3. Dormant when the only signal concerns activity.
4. Healthy / below threshold for the remaining accounts. This means no review-level combination; it proves neither human identity nor activity.

Every flag gives a reason to inspect. No score grants permission to remove an account.

### Look-alike groups

Two current followers qualify as a pair when both link to the same feature node in at least two rows of this table.

| Relationship | Observed property |
| --- | --- |
| `HAS_AVATAR` | `Avatar.hash` |
| `CREATED_IN` | `Cohort.week` |
| `ARRIVED_IN` | `FollowWave.window` |
| `HANDLE_SHAPE` | `Pattern.regex_id` |
| `BIO_TEMPLATE` | `Template.id` |

Repeated links and multiple values in one row count as one family. A blank or missing identifier contributes no evidence. Each qualifying pair gets one `LOOKS_LIKE` edge, directed from the lower account id to the higher one. Its `shared` JSON lists the observed paths and values.

The algorithm splits the pair graph into biconnected blocks. Within each block of at least five followers, removing any one follower leaves the others connected. Each such block becomes a `Ring`. A single bridge edge cannot join two rings. A follower may belong to both blocks at their shared vertex. Separate connections can still place two populations in the same block, and a cycle can qualify with no direct link between most members. These groups describe observed similarities. Their structure alone cannot establish automation or a policy violation.

A ring id hashes the sorted member ids with the algorithm version. Strength is the mean number of shared feature families per internal pair. The per-feature counts show how many pairs share each value. A pair outside a ring retains its evidence.

### Reading the report

The denominator is all distinct current accounts with a `FOLLOWS` edge to `Me`. Historical accounts remain in the graph but do not enter that denominator. Tiers are mutually exclusive. Signal counts overlap and their percentages must not be added.

The default demo reports 300 Dormant accounts (15%), 200 Low-signal accounts (10%) and 1,500 Healthy / below threshold accounts (75%). Unknown activity covers 20 followers (1%) and overlaps the tiers. Each nonempty group shows up to three examples, ordered by username and account id. Empty groups have no examples.

The default graph yields 1,185 qualifying pairs. The largest ring has 40 followers. The others have 25 and 15. Together they cover 80 distinct followers (4%). A follower in multiple rings counts once toward coverage. Ring membership overlaps the base tiers and leaves their scores unchanged.

`report` opens the file read-only and requires a complete saved analysis. It checks current inputs and follower membership, the scoring version and configuration, metadata, account results and every managed flag. A changed input or partial result prompts you to run `score`. Re-scoring clears obsolete managed flags and account fields in one transaction while preserving raw observations and future graph results. A repeat score with unchanged inputs uses a read-only preflight and leaves the file unchanged. A failed transaction rolls back graph changes; Relate can still update file bookkeeping after a writable connection closes.

An older, scored demo can show groups as uncomputed. Run `realcount cluster` to populate them. On subsequent reads the report checks the current feature neighborhoods against `ClusterMeta` and verifies every stored group and managed edge. Run `cluster` again if group evidence changes. If another record references an obsolete ring, the command refuses to discard that reference.

### Tools and AI use

Runtime dependencies are Python, `relate-db==1.4.0` and Typer. Tests use pytest. The optional official Relate CLI can query the committed store.

Perplexity Computer supported the initial research. OpenAI Codex assisted with the code and its tests, and drafted this README. The generated accounts are fictional fixtures for development. This prototype makes no claim to identify bots or improve reach. X policy compliance has not been established.

## Setup and run

Use Python 3.11 or newer. Run these commands from the repository root.

Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\realcount.exe demo
.\.venv\Scripts\realcount.exe report
.\.venv\Scripts\realcount.exe inspect
.\.venv\Scripts\python.exe -m pytest
```

macOS or Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/realcount demo
.venv/bin/realcount report
.venv/bin/realcount inspect
.venv/bin/python -m pytest
```

`demo` scores and clusters a new or existing fixture graph. The JSON output gives elapsed seconds and metadata for each analysis. A fresh clone contains the analyzed default store. `inspect` prints follower and fixture counts. The application disables Relate telemetry before opening a database. macOS and Linux execution has not been verified.

To refresh scores or read machine-readable results:

```sh
realcount score
realcount cluster
realcount report
realcount report --json
```

JSON includes the reference time, scoring version, threshold, denominator, percentages and example observations. `report` never writes scores. It exits with an error when scoring is missing or stale.

To generate a new copy or deliberately rebuild the identified demo:

```sh
realcount demo --database data/example.rl
realcount score --database data/example.rl
realcount cluster --database data/example.rl
realcount report --database data/example.rl --json
realcount demo --rebuild
python scripts/make_demo.py --database data/another-example.rl
```

Use the executable paths above if the virtual environment is not activated. Different seeds require a new destination or `--rebuild`. Generation and scoring refuse arbitrary databases or mixed provenance. Any path inside `data/live` is also refused. Replacement is staged in the destination directory before the final file move. Close other database clients before rebuilding or scoring.

### Optional CLI inspection

Install the [official Relate CLI](https://relatedb.ai/docs/get-started/install/), then run:

```sh
relate --version
relate telemetry off
relate -d data/realcount-demo.rl --read-only --mode envelope "MATCH (a:Account)-[:FOLLOWS]->(:Me) RETURN count(a) AS followers"
```

The query returns `2000`. This store was generated with Relate 1.4.0. Run `relate skill install --agent codex` to install the optional official Codex skill.

To read the stored evidence for every qualifying pair, including pairs outside a ring, run:

```sh
relate -d data/realcount-demo.rl --read-only --mode jsonl --max-rows 0 "MATCH (a:Account)-[p:LOOKS_LIKE {managed_by:'realcount.clustering'}]->(b:Account) RETURN a.id AS follower, b.id AS peer, p.family_count AS families, p.shared AS paths ORDER BY follower, peer"
```

### Contributing

Install gitleaks, then enable the commit hook:

```sh
git config core.hooksPath .githooks
```

The hook scans staged changes for secrets and refuses commits if gitleaks is unavailable. Run `python -m pytest` before committing a code change.

## Where the data lives

`data/realcount-demo.rl` is the committed synthetic store. Every node and relationship carries `synthetic: true` and `provenance: realcount.synthetic.v1`. A `DemoMeta` node records the seed, schema version and digest of the logical generator inputs. `AnalysisMeta` records the current scoring inputs and result digests. Each `FLAGGED.evidence` property is a JSON string containing the supporting observations.

The same seed reproduces the logical data; database bytes can differ between builds. Synthetic identifiers are labels only. The generator fetches no names, avatars or profile URLs and uses no real account data. `data/live/` is reserved and ignored by Git; live data support is future work.

Licensed under Apache-2.0. See [LICENSE](LICENSE).

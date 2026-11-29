# RealCount

Inspect follower signals and supporting observations for 2,000 synthetic accounts in one local Relate file.

## Use case

`demo` builds a follower graph offline and scores observed profile fields. `report` shows the share of followers in each tier and gives examples. It counts followers with unknown activity.

Use `explain` to see why a follower received a flag or qualified for protection. For a follower in a look-alike group, it also shows the features shared with peers. The optional live CLI shows exact follower IDs for your X account. You can authorize a paced block followed by an unblock. [Live setup, costs and recovery](docs/live-mode.md)

`ui` opens a local dashboard with tier percentages and group members. Each account has an evidence view with protection receipts. In Review, you can select individual followers and simulate a block followed by an unblock.

## How it uses Relate

- Mode: single file.
- Why this mode: the committed demo can be opened locally without a database server or account.
- What the graph models: follower edges connect each current `Account` to `Me`. Followers can share an `Avatar`, `Cohort`, `FollowWave`, `Pattern` or computed bio `Template`. The two snapshots show which accounts the owner saw. Other paths record engagement with creator posts and allowlist entries. Each `FLAGGED` edge connects a follower to a `Signal` and records its weight and evidence. Follow `PROTECTED_BY` from the account to find the `Rule` that protects it.

### Fixture composition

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

### Relate capabilities used

The application uses parameterized Cypher, batched writes in a transaction, a uniqueness constraint and read-only queries against a persisted `.rl` store. All application Cypher lives in `realcount/graph.py`. The generator and scorer are pure Python functions. Report formatting lives in `realcount/report.py` and uses verified analysis.

### Scoring rules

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

### Protection and explanations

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

### Bio evidence and search

`bios` compares the observed text of current followers. Unicode normalization uses NFKC before case folding. Numbers remain in the text. Bios need five words to qualify. Coverage counts empty, missing, invalid and short bios separately.

MinHash selects candidate texts by sampling adjacent word pairs. It can miss near matches. RealCount checks candidates with exact Jaccard similarity. Two variants qualify when they share at least 80% of their combined distinct word pairs.

A `Template` holds one repeated text or two qualifying variants. Follow a `BIO_TEMPLATE` edge to read that follower's normalized text. The template stores the shared and combined word-pair counts. A follower can match two templates whose other variants differ. Shared wording alone gives no evidence of identity or intent.

`search-bios` queries the local full-text index on `Account.bio`. Results show the original text of current followers, ranked by relevance. Account id breaks ties. The default limit is 10 and the maximum is 100. A search hit contributes no points to a profile score.

### Look-alike groups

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

### Reading the report

The denominator is all distinct current accounts with a `FOLLOWS` edge to `Me`. Historical accounts remain in the graph but do not enter that denominator. Tiers are mutually exclusive. Signal counts overlap and their percentages must not be added.

The default demo reports 100 Protected by graph evidence (5%), 74 Look-alike group (3.7%), 160 Low-signal (8%), 300 Dormant (15%) and 1,366 Healthy / below threshold (68.3%). Unknown activity covers 20 followers (1%) and overlaps the tiers. Each nonempty group shows up to three examples, ordered by username and account id. Empty groups have no examples.

The default graph yields 1,185 qualifying pairs. The largest ring has 40 followers. The others have 25 and 15. Together they cover 80 distinct followers (4%), including six protected members. A follower in multiple rings counts once toward coverage.

`report` opens the file read-only and requires a complete saved analysis. It checks current inputs and follower membership, the scoring version and configuration, metadata, account results and every managed flag. A changed input or partial result prompts you to run `score`. Re-scoring clears obsolete managed flags and account fields in one transaction while preserving raw observations and future graph results. A repeat score with unchanged inputs uses a read-only preflight and leaves the file unchanged. A failed transaction rolls back graph changes. Relate can still update file bookkeeping after a writable connection closes.

A store without group analysis shows groups as uncomputed. Before scoring, `score` checks source paths and managed protection records. It also verifies saved bio evidence and group results when present. Both `report` and `explain` run the same checks.

After a bio edit or follower change, run `bios`, `cluster`, `protect` and `score` in order. Older stores need the same sequence. If you changed only avatar, cohort, follow-wave or handle-pattern links, run `cluster` then `score`. Protection-only edits need `protect` followed by `score`. Reuse your original `--database` argument for every command.

Each command commits its own transaction. A failure rolls back that command's writes and leaves earlier commits in place. Bio and protection refreshes preserve annotations on retained records. They stop if retiring a record would discard an extra property or label. An external reference to that record also blocks retirement. The error identifies the record so you can move the independent data.

### Tools and AI use

The Python application requires `relate-db==1.4.0` and Typer. Tests use pytest. For the optional dashboard, install `streamlit==1.67.0`. The optional official Relate CLI can query the committed store.

Perplexity Computer supported the initial research. OpenAI Codex assisted with the code and its tests, and drafted this README. The generated accounts are fictional fixtures for development. This prototype makes no claim to identify bots or improve reach. X policy compliance has not been established.

## Setup and run

Use Python 3.11 or newer. Run these commands from the repository root.

Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,ui]"
.\.venv\Scripts\realcount.exe demo
.\.venv\Scripts\realcount.exe report
.\.venv\Scripts\realcount.exe inspect
.\.venv\Scripts\python.exe -m pytest
```

macOS or Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev,ui]'
.venv/bin/realcount demo
.venv/bin/realcount report
.venv/bin/realcount inspect
.venv/bin/python -m pytest
```

`demo` computes bio templates before finding groups. It then records protection and scores current followers. The JSON output gives elapsed seconds and metadata for each analysis. A fresh clone contains the analyzed default store. `inspect` prints follower and fixture counts. The application disables Relate telemetry before opening a database. macOS and Linux execution has not been verified.

### Local dashboard

After installing the extras above, launch from Windows PowerShell:

```powershell
.\.venv\Scripts\realcount.exe ui
```

Open [the local dashboard](http://127.0.0.1:8501). The terminal stays occupied while the server runs. Press Ctrl+C there to stop it.

Choose a database and a different port with:

```powershell
.\.venv\Scripts\realcount.exe ui --database data/realcount-demo.rl --port 8502
```

That command serves [port 8502](http://127.0.0.1:8502). Ports must be between 1024 and 65535. Quote paths containing spaces using your shell's literal-string syntax.

The server binds to `127.0.0.1` with Streamlit telemetry disabled. You can browse the selected file without changing it. Saving approvals or running a simulation writes history there. To validate the file and clear unsaved choices, choose **Reload store**. Details already on screen use the displayed snapshot.

Overview separates exclusive tiers from overlapping coverage. In Groups, choose any member and open its account evidence. Back to group preserves that selection. The Account view also offers every current follower by exact ID, including duplicate usernames.

The graph displays one qualifying pair and its shared features. A relationship table contains the same evidence. Synthetic provenance and the audit reference timestamp stay visible above each view.

Validation failures hide the audit results. Close database readers before running the recovery commands shown by the error. Reuse the original `--database` argument, then press Reload store. Reload never generates a store or refreshes its analyses. Restore a supported synthetic file if the selected file is unreadable or unsupported.

Install `.[ui]` for the dashboard alone, or `.[dev,ui]` for the complete test suite. The core CLI works without Streamlit.

Run the refresh commands in order, then inspect the results in text or JSON.

```sh
realcount bios
realcount cluster
realcount protect
realcount score
realcount report
realcount report --json
realcount explain synthetic-0461
realcount explain "@synthetic00000461" --json
realcount search-bios "giveaway" --limit 5 --json
```

JSON includes the reference time, scoring version, threshold, denominator, percentages and example observations. `report` never writes scores. It exits with an error when scoring is missing or stale.

To generate a new copy or deliberately rebuild the identified demo:

```sh
realcount demo --database data/example.rl
realcount bios --database data/example.rl
realcount cluster --database data/example.rl
realcount protect --database data/example.rl
realcount score --database data/example.rl
realcount report --database data/example.rl --json
realcount explain synthetic-0301 --database data/example.rl --json
realcount search-bios "giveaway" --database data/example.rl --limit 5 --json
realcount demo --rebuild
python scripts/make_demo.py --database data/another-example.rl
```

Use the executable paths above if the virtual environment is not activated. Different seeds require a new destination or `--rebuild`. Generation and scoring refuse arbitrary databases or mixed provenance. Any path inside `data/live` is also refused. Replacement is staged in the destination directory before the final file move. Close other database clients before rebuilding or scoring.

### Review and simulate

Close other database clients before making a fresh working copy. From the repository root in PowerShell, use an unused filename for the copy.

```powershell
$reviewStore = Join-Path (Get-Location) 'data/review-example.rl'
[System.IO.File]::Copy((Resolve-Path 'data/realcount-demo.rl').Path, $reviewStore)
$plan = .\.venv\Scripts\realcount.exe plan --database $reviewStore --max 3 | ConvertFrom-Json
$plan.accounts | Format-Table id, tier, activity, eligible, status
```

The first page of the bundled demo includes `synthetic-0001`. Inspect its evidence with `explain`. If you choose that account for simulation, pass its exact ID to `approve`.

```powershell
.\.venv\Scripts\realcount.exe explain synthetic-0001 --database $reviewStore
.\.venv\Scripts\realcount.exe approve synthetic-0001 --review-token $plan.review_token --database $reviewStore
.\.venv\Scripts\realcount.exe execute --dry-run --database $reviewStore
.\.venv\Scripts\realcount.exe plan --database $reviewStore --max 3
```

`plan` opens the store read-only and shows up to 25 accounts by default. Use a positive `--max` to change the page size or `--offset` to skip preceding rows.

Eligible accounts appear first. Alongside dormant and low-signal accounts, the plan includes members of look-alike groups. Ordinary below-threshold accounts stay off the list. At the end you can inspect protection receipts, including mutual follows and independent annotations. Any protection rules out simulation even when a follower has flags.

Pass one or more exact IDs from the same page to `approve`. The token identifies the owner, file, evidence and queue you reviewed. If any of them changes, run `plan` again. Saving a fresh selection retires pending approvals based on earlier evidence. You can still inspect those decisions in the history.

`execute` simulates the approved queue in one transaction by default and reports zero real removals. A repeat run skips completed actions. The simulation command rejects `--confirm` and `--live`. Simulations have no pacing or daily limit. Page size controls only how many accounts you see.

Open the same file in the dashboard with this command.

```powershell
.\.venv\Scripts\realcount.exe ui --database $reviewStore
```

Choose Review and check each account you intend to simulate. Read the selected IDs, then choose **Approve selected IDs for simulation**. **Simulate approved queue** records both steps locally. Choosing a group or opening an account grants no approval.

Each user `Decision` stores its timestamp, owner, target ID and evidence digest. Follow `APPROVES` to its two `Action` nodes of kind `soft_block`. From either action, `TARGETS` reaches the account you selected. Both steps start as `approved`. Running the simulation timestamps the `simulated_block` and `simulated_unblock` steps without changing the original follow edges. Approval covers only this simulation.

For a short list, use **Remove this follower** on the X website. The account can follow you again. Blocking removes both follow directions and unblocking does not restore them. Blocked accounts can still see public posts. Muting changes what you see and leaves the follows intact. [Remove a follower](https://help.x.com/en/using-x/following-faqs), [block endpoint](https://docs.x.com/x-api/users/block-user), [blocking and unblocking](https://help.x.com/en/using-x/blocking-and-unblocking-accounts), [muting accounts](https://help.x.com/en/using-x/x-mute).

### Ask an agent

Connect Codex to the read-only Relate MCP server to ask why a follower scored four points and still qualified for protection. [Setup](docs/agent-access.md) · [Six questions](prompts/agent.md) · [Answers from the demo](docs/agent-example.md)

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

To inspect the stored protection receipts for one follower, run:

```sh
relate -d data/realcount-demo.rl --read-only --mode jsonl "MATCH (:Account {id:'synthetic-0461'})-[p:PROTECTED_BY]->(r:Rule) RETURN r.code AS reason, p.evidence AS paths"
```

### Contributing

Install gitleaks, then enable the commit hook:

```sh
git config core.hooksPath .githooks
```

The hook scans staged changes for secrets and refuses commits if gitleaks is unavailable. Run `python -m pytest` before committing a code change.

## Where the data lives

`data/realcount-demo.rl` is the committed synthetic store. Every node and relationship carries `synthetic: true` and `provenance: realcount.synthetic.v1`. The seed and schema version live on the `DemoMeta` node alongside a digest of the logical generator inputs. For the current scoring inputs and result digests, read `AnalysisMeta`. Each `FLAGGED.evidence` property is a JSON string containing the supporting observations.

The same seed reproduces the logical data. Database bytes can differ between builds. Synthetic identifiers are labels only. The generator uses only synthetic account data, including local names and avatars. It never fetches a profile URL. Optional live commands store private data under `.realcount/data/live/` in the current user's home directory. [Owner storage and recovery](docs/live-mode.md)

Licensed under Apache-2.0. See [LICENSE](LICENSE).

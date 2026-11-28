# Review your own X followers

Start with an offline estimate. It includes one identity lookup. The output shows what it costs to read each side of the follow relationship and the owner's block list.

```sh
realcount live --help
realcount live estimate --followers 5000 --page-size 100 --max-pages 50
```

At the standard category price of $0.010 per user, 5,000 follower resources alone cost an estimated $50. This example gives a $105.01 upper bound for the three lists and identity. The block list uses $0.001 per resource. A short page can lead to another page. The page limit applies to each list traversal. The adapter requests no Post expansions and assumes no owned-read discount. Check current prices and available credits in your developer console before granting a budget. [X pricing](https://docs.x.com/x-api/getting-started/pricing)

## Configure user grants

Use your own developer app to obtain OAuth 2.0 Authorization Code with PKCE user access tokens. Supply them to the command process through a secret manager or environment. RealCount reads these variables by name.

| Variable | Required scopes | Used for |
| --- | --- | --- |
| `REALCOUNT_X_READ_USER_TOKEN` | `tweet.read users.read follows.read block.read` | Identity, followers, following and current blocks |
| `REALCOUNT_X_WRITE_USER_TOKEN` | `tweet.read users.read block.write` | Owner check for the grant that sends both writes |

Register your app's redirect URI before requesting the scopes for each grant. On callback, verify the OAuth state before exchanging the code. Your app handles token refresh. An xAI inference key or X app-only bearer cannot authorize these calls. Both grants must resolve to the same numeric owner. An account rename preserves that identity. If you need the ID, budget a separate lookup in your own app. Read `data.id` from its authenticated `GET /2/users/me` response. [User token flow](https://docs.x.com/fundamentals/authentication/oauth-2-0/user-access-token) · [Authenticated identity](https://docs.x.com/x-api/users/get-my-user) · [Followers](https://docs.x.com/x-api/users/get-followers) · [Blocked users](https://docs.x.com/x-api/users/get-blocking) · [Block](https://docs.x.com/x-api/users/block-user) · [Unblock](https://docs.x.com/x-api/users/unblock-user)

## Ingest and review

The PowerShell examples use fictional IDs. Replace them and choose your budget. Ingest makes billable reads. Choose a page size and page count large enough to finish each of the three lists.

```powershell
$owner = '101'
$target = '202'
$budget = Read-Host 'Total dollar ceiling for this owner ledger'
$reads = @('--cap-usd', $budget, '--page-size', '100', '--max-pages', '50')
realcount live ingest --owner-id $owner @reads
realcount live plan --owner-id $owner --limit 25 --offset 0
$review = realcount live plan $target --owner-id $owner | ConvertFrom-Json
$review.accounts
$review.limitation
```

Pass repeatable `--allowlisted-id` and `--engaged-id` options to ingest for known fans. The ledger retains these safeguards across refreshes. Each selected ID must appear among your followers. Its profile must show that the account is unverified and unprotected. Mutuals and accounts you already block can appear in the plan with `eligible_for_review: false`. You cannot approve those rows. Engagement and allowlist coverage depend on the IDs you supplied. Recent posting remains unknown. The plan does not rank followers or infer arrival dates from page order.

Check each target's engagement and your allowlist before clearing it. Blocking removes follow links in both directions. The person can follow you again once you unblock them. X also provides a manual Remove this follower command. [X follower controls](https://help.x.com/en/using-x/following-faqs)

```powershell
realcount live approve $target --owner-id $owner --review-token $review.review_token --clear-unknown $target
realcount live execute --owner-id $owner
realcount live status --owner-id $owner
```

Plan the exact IDs you will approve together, then repeat `--clear-unknown ID` for each. No account starts selected. By default, execute previews the local queue without credentials or network requests. This costs no daily slots.

A snapshot is fresh for one hour from the start of its refresh. An interrupted ingest suspends new starts. You can still inspect earlier evidence and action history. Rerun ingest with the same bounds to continue. Use `--restart` if a cursor expires or pages conflict. Changing the bounds also requires a restart. Once ingest finishes, review the new snapshot and approve your selection again.

## Confirm a removal

Check endpoint-level prices with your app. Published interaction categories do not establish the charges for block and unblock. Enter a conservative upper bound per request for each. Each new start checks both credential identities. It reads the follow relationships in both directions and checks the owner's block list. Reads and writes consume the accepted lifetime ceiling even when a request fails. Subsequent commands share those reservations. Raise the total only when you accept the additional spend.

With the example page limits, each confirmed target can reserve up to $105.02 in fresh reads before the block. This is additional to ingest. Cleanup covers another unblock. Its allowance includes two identity checks and up to $5 in block-list reads. A resolved decision releases the unused allowance. If a crash interrupts that bookkeeping, the next owner session that can update the ledger releases it. Request reservations remain charged against the local ceiling regardless of actual settlement.

```powershell
$block = Read-Host 'Verified block dollar ceiling per request'
$unblock = Read-Host 'Verified unblock dollar ceiling per request'
realcount live execute --owner-id $owner @reads --block-usd $block --unblock-usd $unblock --confirm
```

Type the exact phrase only if you approve every listed ID. For the fictional selection above it reads `REMOVE 101 1 202`. The adapter reserves the pair and its cleanup allowance before starting.

The daily quota allows 25 starts per UTC day. Each attempt counts once on every UTC day when the block request could have reached X. RealCount chooses a random minimum interval of 30 to 90 seconds between starts, including across invocations. The interval runs from the block response. Provider reads or local storage can make the gap longer. An acknowledged block proceeds directly to unblock. X can change between the final read and write. Avoid simultaneous block-list edits in other clients.

## Recover an interrupted run

Confirmed execution reports totals for the decisions selected by that invocation. The command exits with an error if it stops early. Check the JSON output even on failure.

| Field | Meaning |
| --- | --- |
| `removed` | Both writes received matching acknowledgements. `real_successes` gives the same count. |
| `failed` | X rejected a write. A rejected unblock still needs cleanup. |
| `uncertain` | The journal cannot confirm the historical pair. |
| `unstarted` | The selected decision has no dispatched or unresolved write. A failure during preflight can leave the whole selection here. |
| `cleanup_targets` | IDs with outstanding work anywhere in this owner's journal. `cleanup_required` counts them. |

After a process exit, run `realcount live status --owner-id $owner`. Its `outcomes` totals cover all decisions in that owner's history. Inspect the action receipts for an individual target. If journal verification fails, the execution summary sets `results_verified: false` and reports unknown counts as `null`. Check today's starts and any provider cooldown before resuming. Outstanding cleanup takes priority over new starts.

| Status | Next action |
| --- | --- |
| `approved` | Preview, then confirm the exact current queue. Refresh and review again if the snapshot expired. |
| `blocked` or `unblock_rejected` | Run recovery below. It checks both identities and current block status. If the block is present it sends only unblock, with no daily slot or pacing delay. |
| `block_intent`, `unblock_intent`, `block_unknown` or `unblock_unknown` | Run recovery to observe the target. If a block is present, inspect its origin in X and decide whether to clear it manually. Repeat recovery when it is absent. |
| `block_rejected` | For a 403, inspect the grant scopes. A 429 supplies a reset time when available. Explicit resume is required after cooldown. A new attempt for this target requires fresh ingest and approval. |
| `block_not_sent` | A local check stopped the block after its intent was saved. Ingest again and review the target before a new attempt. |
| `reconciled_absent` | A complete block-list read showed absence. Cleanup is clear and the historical result stays uncertain. |
| `complete` | Both writes received consistent acknowledgements. The decision is finished. |

```powershell
realcount live recover $target --owner-id $owner @reads --unblock-usd $unblock --confirm
```

The prompt says `OBSERVE` for an uncertain write and `CLEANUP` when recovery can send unblock. The block list shows whether you currently block the target. It cannot identify who placed the block or link it to an earlier RealCount attempt. Ingest and execute halt immediately on 403 or 429. After the cooldown and any grant repair, use `--resume` on the intended ingest or confirmed execute. Explicit recovery observes the same cooldown. Timeouts and server errors leave a write unresolved. A successful response requires one Content-Length header or plain chunked framing with an empty trailer. Malformed replies leave the write unresolved, including a contradictory unblock flag.

After a crash with no saved block response, recovery sets the next start deadline from the observation time. Older receipts with whole-second timestamps use the end of the recorded second and the maximum interval. Cleanup itself can proceed during this wait.

## Local storage and test coverage

The current user's home directory contains `.realcount/data/live/<owner-id>.rl`. Relate stores snapshot pages and each decision with its manual clearance. The graph links each attempt and recovery observation to its target. The adjacent SQLite file reserves spend before every potentially billable request, including the first identity lookup. It can exist after an unsuccessful identity check. Only a matching identity creates the live graph. Close all clients before backing up the two files together. A file lock serializes owner operations through dispatch and persistence.

The spending cap and daily quota apply to each X owner within one local user account on one machine. Deleting the owner files erases local history, and an older backup can restore only what it contains. Protect the backups and directory permissions. Synthetic tests exercise the HTTP adapter and CLI consent, with separate processes for locking and crash recovery. Live grant access and endpoint entitlements remain unverified. The tests establish no provider billing or read-after-write guarantees.

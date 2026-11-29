# Review followers from the command line

Close other database clients before making a fresh working copy. From the repository root in PowerShell, use an unused filename. Stop if the copy fails.

```powershell
$reviewStore = Join-Path (Get-Location) 'data/review-cli.rl'
[System.IO.File]::Copy((Resolve-Path -LiteralPath 'data/realcount-demo.rl').Path, $reviewStore)
```

Read the queue on that copy.

```powershell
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

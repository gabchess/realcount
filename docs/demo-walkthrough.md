# Follow a follower through the demo

Open the dashboard from [Setup and run](../README.md#setup-and-run). The **Synthetic demo** badge identifies the fictional accounts. All observations use the audit time shown on screen.

## Read the count

On **Overview**, each of the 2,000 followers appears in one tier.

| Follower tier | Accounts |
| --- | ---: |
| Healthy / below threshold | 1,366 |
| Dormant | 300 |
| Low-signal | 160 |
| Protected by graph evidence | 100 |
| Look-alike group | 74 |

Under **Coverage across tiers**, 80 followers belong to groups. Six of those followers qualify for protection, leaving 74 in the look-alike tier. Activity is unknown for 20 followers. That count overlaps the tiers.

## Open the largest group

Choose **Explore groups**. In the **Group** menu, choose **40 members**. The other groups have 25 and 15 members.

Under **Shared feature evidence**, all 780 pairs share a default photo and a handle pattern. These accounts also share a creation week. The demo recorded the followers in the same batch, which it calls a `FollowWave`.

![Largest group and the features shared by its members](screenshots/largest-group.png)

## Find the follower who replied

In **Group member**, select `synthetic-0461`. Choose **Open account**. Under **Protection**, the reply and repost each link this follower to a post by `synthetic-me`, the creator. Two likes bring the count to four interactions with the creator's posts.

Scroll to **Observed signals**. The follower has four profile points for an empty bio, a default photo, digits in its name and a high following-to-follower ratio. Group membership adds zero points. The post interactions put this follower in **Protected by graph evidence**, which excludes it from simulation. Shared features alone cannot tell you who runs an account or whether it broke a rule.

![Protected follower and its interactions with the creator's posts](screenshots/protected-follower.png)

## Try one approval on a copy

Stop the dashboard with Ctrl+C and close other database clients. Make a fresh copy before saving anything. In PowerShell, choose an unused filename.

```powershell
$reviewStore = Join-Path (Get-Location) 'data/review-example.rl'
[System.IO.File]::Copy((Resolve-Path -LiteralPath 'data/realcount-demo.rl').Path, $reviewStore)
```

Once the copy succeeds, start the dashboard on that file.

```powershell
.\.venv\Scripts\realcount.exe ui --database "$reviewStore"
```

On macOS or Linux, use a new temporary directory.

```sh
reviewDir=$(mktemp -d) && cp data/realcount-demo.rl "$reviewDir/review.rl" && .venv/bin/realcount ui --database "$reviewDir/review.rl"
```

1. Open [the dashboard](http://127.0.0.1:8501).
2. Choose **Review**. Each eligible account starts unchecked.
3. Check the path under **Local store**. Continue only if it points to your copy.
4. Check **Select for simulation** on the row for `synthetic-0001`.
5. Check **Selected account IDs**. Continue only if `synthetic-0001` is the sole entry.
6. Choose **Approve selected IDs for simulation**. The queue shows one account approved.
7. Choose **Simulate approved queue**. The message reports **Real removals: 0**.
8. Open **Recent decisions and simulated steps**. The simulated block and unblock appear here. Both follow directions stay as they were.

The dashboard writes these steps to your copy. For the same simulation in a terminal, see [Review followers from the command line](follower-review.md).

## Ask the graph

Try “Which flagged followers interacted with the creator's posts?” The [recorded answer](agent-example.md#which-flagged-followers-had-engagement-protection) names five followers and traces the post interactions. To repeat the query, validate the file and connect the [read-only Relate MCP server](agent-access.md). After an edit, validate the copy and reopen the reader so the answer uses the current snapshot.

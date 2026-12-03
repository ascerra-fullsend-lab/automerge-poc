# Merge policy test repository

A small repository for trying one question:

**Can a pull request written by an agent merge with no person approving it, using GitHub's own
branch rules plus one extra check?**

The pull requests in this repository are the test cases. Each one carries a "Merge policy" comment
that shows which conditions held and which did not.
[See the pull requests](https://github.com/ascerra-fullsend-lab/automerge-poc/pulls?q=is%3Apr+sort%3Acreated-asc).

## What is here

| File | What it does |
|---|---|
| [`policy/ruleset.json`](policy/ruleset.json) | The branch rules on `main`: changes arrive by pull request only, nobody can bypass, code owners must approve their paths, review threads must be resolved, two checks are required (`ci` and `merge-policy`), and merges go through the merge queue. The number of required approvals is 0, because the `merge-policy` check decides when a person's approval is needed. |
| [`CODEOWNERS`](CODEOWNERS) | Every path has an owner except `app/`, `tests/`, `docs/` and this README. A pull request that touches only those can merge without a person. Everything else, including the rules themselves, needs a person. The `merge-policy` check reads this file itself, because GitHub's code-owner rule did not hold a pull request whose author owns the file ([#21](https://github.com/ascerra-fullsend-lab/automerge-poc/pull/21)). |
| [`policy/gate.py`](policy/gate.py), [`policy/automerge.json`](policy/automerge.json) | The one extra check. It reads the pull request through the API and reports `merge-policy`. |
| [`.github/workflows/merge-policy.yml`](.github/workflows/merge-policy.yml) | Runs the check from the default branch, on every change to a pull request and again on the exact commit in the merge queue. |
| [`.github/workflows/pull-request-changed.yml`](.github/workflows/pull-request-changed.yml) | An empty workflow whose only job is to tell `merge-policy` that a pull request changed. |
| [`.github/workflows/stand-in-review.yml`](.github/workflows/stand-in-review.yml), [`stand-in-triage.yml`](.github/workflows/stand-in-triage.yml) | Stand-ins for the review and triage agents, started by hand. |

## The two doors

A pull request passes `merge-policy` through one of two doors.

**People door.** A person with write access, who is not the author, approved the current commit.
This is the normal way to merge and it keeps working.

**Agent door.** Every one of these holds:

| Condition | Why it is there |
|---|---|
| Opened by the code agent | The door is for agent work only. A person cannot use it to skip review of their own change. |
| Every commit written by an agent | The same reason: one commit from anyone else and a person has to look. |
| Review agent approved this exact commit | An approval of an older commit says nothing about what was pushed after it. GitHub carries an approval over to a newer commit when the change itself stays the same (a rebase, a merge from `main`, an empty commit). |
| No person objected | A request for changes or a `hold` label from a person always wins. |
| A trusted person asked for it | The pull request closes one issue. A trusted person wrote that issue and triage marked it ready, or a person with write access marked it ready. Nobody on the internet can steer a change into `main` by writing an issue. |
| No protected path touched | The rules, the workflows and every path that has a code owner never go through this door. |
| Small and low risk | A size limit, and a risk label that the review agent set. |
| Review agent is trusted right now | A measured share of the review agent's approvals that were right, with a floor, a minimum number of samples and a maximum age. An old or missing measurement closes the door. |
| Auto-merge is switched on | One repository variable turns the door off for everyone. |

GitHub's own rules check the rest: green checks, resolved threads and the merge queue. GitHub's
code-owner rule is switched on as well, but nothing here depends on it.
The pull request is set to merge automatically when it is opened; the rules decide when that happens.

## Stand-ins used here

No model runs in this repository.

- The **code agent** is played by the repository owner's account.
- The **review agent** and the **triage agent** are played by the identity GitHub gives to workflows
  (`github-actions[bot]`), started by hand.
- This organization does not let that identity approve pull requests. So the stand-in's approval is
  a comment review that starts with `Verdict: approve`, and `policy/automerge.json` says to read it
  that way. A real review agent has its own identity and posts a real approval.
- The trust numbers are test inputs, not measurements of anything.

## Limits of this test

- The `merge-policy` check is posted by the workflow identity. In real use it should be posted by
  an app of its own, so that no other workflow can post a check with the same name.
- "Written by an agent" reads the author recorded on each commit. Signed commits would make that
  stronger.
- The link from a pull request to its issue is read from the pull request text.
- GitHub's code-owner rule held none of the pull requests here. The account that plays the code
  agent owns every path, and the rules ask for zero approvals; this test cannot tell which of the
  two is the reason.
- The check reads the code-owner patterns GitHub documents. A line it cannot read counts as owning
  everything, so a person has to look.
- The people door needs a second person with write access, which this repository does not have.
- Changing the rules themselves needs a second person too. Here an administrator switches the rules
  off for that one push. Doing so also cancels pending automatic merges on open pull requests.

## Try it

```sh
R=ascerra-fullsend-lab/automerge-poc
gh workflow run stand-in-triage.yml -R $R -f issue=NUMBER
gh workflow run stand-in-review.yml -R $R -f pr=NUMBER -f verdict=approve -f risk=risk/low
gh workflow run merge-policy.yml    -R $R -f pr=NUMBER      # check a pull request again
gh variable set AUTOMERGE_ENABLED   -R $R --body false      # close the agent door
python3 policy/gate.py --repo $R --pr NUMBER                # print the table, change nothing
```

## Results

Run on 3 December 2026 (UTC). Every pull request was opened by the code-agent stand-in, with auto-merge switched on.
No person approved any of them.

| Pull request | Case | What happened |
|---|---|---|
| #4 | everything in order | Merged by itself, 82 seconds after the review stand-in approved. |
| #6 | touches the rules | Held. No protected path touched: policy/automerge.json |
| #8 | a push after the approval | A commit pushed while the pull request sat in the merge queue was refused by GitHub (GH006, protected branch update failed). The approved commit merged; the extra commit never reached main. |
| #10 | a commit from someone else | Held. Every commit written by an agent: dd129a9 by an unknown author |
| #11 | nobody asked for it | Held. A trusted person asked for it: it closes no issue |
| #13 | a person said hold | Held. No person objected: label hold |
| #15 | review agent says high risk | Held. Small and low risk: 6 changed lines (limit 400), risk/high |
| #17 | review agent not trusted right now | Held. Review agent is trusted right now: 187 of 200 approvals judged right (93.5%); the floor is 99% (test input, not a real measurement) |
| #19 | a push after the approval, before the queue | Held. Review agent approved this exact commit: approved on `1e19770`, head is `609f58c` |
| #21 | a file with a code owner | The pull request author is the code owner of this file, and GitHub did not ask for another code owner. It merged through the agent door. The check has read the code-owner file itself since then; #25 is the same kind of change again. |
| #25 | a file with a code owner, after the fix | Held. No protected path touched: `.gitignore` (code owner: @ascerra); Review agent is trusted right now: 187 of 200 approvals judged right (93.5%); the floor is 99% (test input, not a real measurement) |

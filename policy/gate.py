#!/usr/bin/env python3
"""merge-policy: decide whether a pull request may merge without a person approving it.

GitHub's branch rules already enforce green checks, resolved threads, the merge queue and the
removal of stale approvals. This script adds only what those rules cannot say, and reports the
result as one required check named `merge-policy`.

A pull request passes through one of two doors:
  people door  - a person with write access (not the author) approved the current head commit
  agent door   - every condition in the table below holds

Usage:
  gate.py --repo OWNER/NAME --pr N                 print the table (read-only)
  gate.py --repo OWNER/NAME --pr N --post          also write the check and a comment on the pull request
  gate.py ... --sha SHA --final                    final check on a merge-queue commit (pass or fail)
  gate.py ... --policy FILE                        use this policy file instead of policy/automerge.json

Reads through `gh api` with the token in the environment. Standard library only.
"""
import argparse
import base64
import datetime
import json
import os
import re
import subprocess
import sys

CHECK_NAME = "merge-policy"
MARKER = "<!-- merge-policy -->"
WRITE_LEVELS = {"admin", "maintain", "write"}


def gh(path, method="GET", body=None, ok_fail=False):
    args = ["gh", "api", "-X", method, path]
    if body is not None:
        args += ["--input", "-"]
    r = subprocess.run(args, input=json.dumps(body) if body is not None else None,
                       capture_output=True, text=True)
    if r.returncode != 0:
        if ok_fail:
            return None
        sys.exit(f"gh api {method} {path} failed: {r.stderr.strip()[:300]}")
    return json.loads(r.stdout) if r.stdout.strip() else None


def pages(path, cap=30):
    rows = []
    for page in range(1, cap + 1):
        sep = "&" if "?" in path else "?"
        chunk = gh(f"{path}{sep}per_page=100&page={page}")
        rows += chunk
        if len(chunk) < 100:
            return rows
    return rows


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def login(user):
    return (user or {}).get("login")


def can_write(repo, who):
    perm = gh(f"repos/{repo}/collaborators/{who}/permission", ok_fail=True) or {}
    return perm.get("permission") in WRITE_LEVELS


def timeline(repo, number):
    return pages(f"repos/{repo}/issues/{number}/timeline")


def label_setters(events):
    """Who put each label on, from the timeline. Anyone with triage access can set a label, so a
    label only counts below when the right identity set it."""
    setters = {}
    for e in events:
        name = (e.get("label") or {}).get("name")
        if e.get("event") == "labeled":
            setters[name] = login(e.get("actor"))
        elif e.get("event") == "unlabeled":
            setters.pop(name, None)
    return setters


def owner_pattern(pattern):
    """One pattern from the code-owner file as a regular expression, or None when this check cannot
    read it. Follows the rules GitHub documents: a slash at the start or in the middle ties the
    pattern to the root, a trailing slash means a folder and everything in it, `dir/*` means the
    files directly in `dir`, and any other match covers a file or a whole folder."""
    if pattern.startswith("!") or "[" in pattern or "\\" in pattern:
        return None
    tied_to_root = "/" in pattern.rstrip("/")
    body = pattern.strip("/")
    out, i = "", 0
    while i < len(body):
        if body.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif body.startswith("**", i):
            out, i = out + ".*", i + 2
        elif body[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif body[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(body[i]), i + 1
    end = "/.*" if pattern.endswith("/") else "" if body.endswith("/*") else "(?:/.*)?"
    return re.compile("^" + ("" if tied_to_root else "(?:.*/)?") + out + end + "$")


def code_owner_rules(repo, ref):
    """The code-owner file on the base branch, as (pattern, owners) in file order. GitHub uses the
    first file it finds in `.github/`, the root, then `docs/`."""
    for where in (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"):
        found = gh(f"repos/{repo}/contents/{where}?ref={ref}", ok_fail=True)
        if found and found.get("content"):
            rules = []
            for line in base64.b64decode(found["content"]).decode("utf-8", "replace").splitlines():
                parts = line.split(" #")[0].split()
                if parts and not parts[0].startswith("#"):
                    rules.append((parts[0], parts[1:]))
            return rules
    return []


def code_owners(path, rules):
    """Who owns a path: the last line that matches wins, and a line with no owner means nobody.
    A line this check cannot read counts as owning everything, so a person has to look."""
    owners = []
    for pattern, names in rules:
        rx = owner_pattern(pattern)
        if rx is None:
            owners = [f"an unreadable line (`{pattern}`)"]
        elif rx.match(path):
            owners = names
    return owners


def latest_verdicts(reviews, reviewer=None, comment_verdicts=None):
    """Each reviewer's most recent approve / request-changes / dismissed review.

    Where GitHub does not let the review agent's identity approve, the policy can list the opening
    words of a comment review that stand for its verdict (`review_agent_comment_verdicts`)."""
    latest = {}
    for r in sorted(reviews, key=lambda r: r.get("submitted_at") or ""):
        if r["state"] == "COMMENTED" and login(r["user"]) == reviewer:
            for opening, state in (comment_verdicts or {}).items():
                if (r.get("body") or "").startswith(opening):
                    r = dict(r, state=state)
        if r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[login(r["user"])] = r
    return latest


def evaluate(repo, number, policy, env):
    pr = gh(f"repos/{repo}/pulls/{number}")
    head = pr["head"]["sha"]
    author = login(pr["user"])
    reviews = pages(f"repos/{repo}/pulls/{number}/reviews")
    commits = pages(f"repos/{repo}/pulls/{number}/commits")
    files = pages(f"repos/{repo}/pulls/{number}/files")
    labels = {l["name"] for l in pr["labels"]}
    reviewer = policy["review_agent"]
    verdicts = latest_verdicts(reviews, reviewer, policy.get("review_agent_comment_verdicts"))
    setters = label_setters(timeline(repo, number))
    agents = set(policy["code_agents"])
    rows = []

    def row(name, ok, detail):
        rows.append({"name": name, "ok": bool(ok), "detail": detail})

    # --- people door -------------------------------------------------------------------------
    person_ok = None
    for who, r in verdicts.items():
        if who == author or r["user"]["type"] != "User":
            continue
        if r["state"] == "APPROVED" and r["commit_id"] == head:
            if can_write(repo, who):
                person_ok = who
    objectors = sorted(w for w, r in verdicts.items()
                       if r["user"]["type"] == "User" and r["state"] == "CHANGES_REQUESTED")

    # --- agent door --------------------------------------------------------------------------
    is_agent_pr = author in agents
    row("Opened by the code agent", is_agent_pr and pr["head"]["repo"] and
        pr["head"]["repo"]["full_name"] == repo and not pr["draft"],
        f"author `{author}`" + ("" if is_agent_pr else " is not a code agent")
        + (", draft" if pr["draft"] else ""))

    strangers = []
    for c in commits:
        a, m = login(c.get("author")), login(c.get("committer"))
        if a not in agents or (m not in agents and m != "web-flow"):
            strangers.append(f"{c['sha'][:7]} by {a or 'an unknown author'}")
    row("Every commit written by an agent", commits and not strangers,
        plural(len(commits), "commit") if not strangers else "; ".join(strangers[:4]))

    rv = verdicts.get(reviewer)
    approved_head = bool(rv and rv["state"] == "APPROVED" and rv["commit_id"] == head)
    detail = ("no verdict from the review agent yet" if not rv else
              f"{rv['state'].lower().replace('_', ' ')} on `{rv['commit_id'][:7]}`, head is `{head[:7]}`")
    ready = policy["ready_label"]
    if approved_head and not (ready in labels and setters.get(ready) == reviewer):
        approved_head, detail = False, detail + f", but the review agent has not set `{ready}`"
    row("Review agent approved this exact commit", approved_head, detail)

    blocking = sorted(labels & set(policy["blocking_labels"]))
    row("No person objected", not objectors and not blocking,
        "none" if not objectors and not blocking else
        "; ".join(([f"changes requested by {', '.join(objectors)}"] if objectors else [])
                  + ([f"label {', '.join(blocking)}"] if blocking else [])))

    asked = requester(repo, pr, policy)
    row("A trusted person asked for it", asked[0], asked[1])

    limit_hit = len(files) >= 3000
    paths = sorted({x for f in files for x in (f["filename"], f.get("previous_filename")) if x})
    owner_rules = code_owner_rules(repo, pr["base"]["ref"])
    touched = []
    for x in paths:
        if any(x.startswith(p) for p in policy["protected_paths"]):
            touched.append(f"`{x}`")
        elif code_owners(x, owner_rules):
            touched.append(f"`{x}` (code owner: {', '.join(code_owners(x, owner_rules))})")
    row("No protected path touched", files and not touched and not limit_hit,
        plural(len(files), "file") + ", none protected and none with a code owner" if not touched
        else ", ".join(touched[:4]))

    size = pr["additions"] + pr["deletions"]
    risk = sorted(l for l in labels if l.startswith("risk/"))
    by_reviewer = len(risk) == 1 and setters.get(risk[0]) == reviewer
    risk_ok = by_reviewer and risk[0] in policy["allowed_risk_labels"]
    row("Small and low risk", size <= policy["max_changed_lines"] and risk_ok,
        f"{size} changed lines (limit {policy['max_changed_lines']}), "
        + ("no single risk label" if len(risk) != 1 else
           risk[0] + ("" if by_reviewer else f" set by {setters.get(risk[0])}, not the review agent")))

    row("Review agent is trusted right now", *trust(policy["trust"], env))
    row("Auto-merge is switched on", env.get("AUTOMERGE_ENABLED") == "true",
        "repository variable AUTOMERGE_ENABLED is " + repr(env.get("AUTOMERGE_ENABLED", "")))

    agent_ok = all(r["ok"] for r in rows)
    unmet = [r["name"] for r in rows if not r["ok"]]
    if agent_ok:
        verdict, title = "pass", "Allowed without a person: every agent condition holds"
    elif person_ok and not objectors:
        verdict, title = "pass", f"Allowed: approved by a person ({person_ok})"
    else:
        verdict, title = "wait", ("Waiting for a person: " + str(len(unmet)) + " agent condition"
                                  + ("s" if len(unmet) != 1 else "") + " not met")
    return {"verdict": verdict, "title": title, "rows": rows, "head": head, "number": number,
            "door": "agent" if agent_ok else ("people" if verdict == "pass" else "none"), "url": pr["html_url"]}


def requester(repo, pr, policy):
    """The change must trace back to a person the project trusts. The pull request closes exactly one
    issue, and either a trusted person wrote it and triage marked it ready, or a person with write
    access marked it ready themselves."""
    pattern = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+(?:https://github\.com/"
                         + re.escape(repo) + r"/issues/|#)(\d+)", re.I)
    numbers = sorted({int(n) for n in pattern.findall(pr.get("body") or "")})
    if len(numbers) != 1:
        return False, "it closes no issue" if not numbers else "it closes more than one issue"
    n = numbers[0]
    issue = gh(f"repos/{repo}/issues/{n}", ok_fail=True)
    if not issue or "pull_request" in issue:
        return False, f"#{n} is not an issue"
    who, assoc = login(issue["user"]), (issue.get("author_association") or "NONE")
    ready = policy["ready_to_code_label"]
    setter = label_setters(timeline(repo, n)).get(ready)
    if ready not in {l["name"] for l in issue["labels"]} or setter is None:
        return False, f"issue #{n} is not marked `{ready}`"
    if setter not in policy["triage_agents"]:
        if can_write(repo, setter):
            return True, f"issue #{n} by {who}, marked ready by {setter}, who has write access"
        return False, f"`{ready}` on #{n} was set by {setter}, who may not"
    if issue["user"]["type"] == "User" and (assoc in policy["trusted_requesters"] or can_write(repo, who)):
        return True, f"issue #{n} by {who}, marked ready by {setter}"
    return False, (f"issue #{n} was written by {who} ({assoc.lower()}); "
                   "a person with write access has to mark it ready")


def trust(rule, env):
    """The measured share of the review agent's approvals that were right, kept in repository variables."""
    ok, detail = trust_numbers(rule, env)
    source = (env.get("REVIEW_TRUST_SOURCE") or "").strip()
    return ok, detail + (f" ({source})" if source else "")


def trust_numbers(rule, env):
    try:
        passed, total = int(env["REVIEW_TRUST_PASSED"]), int(env["REVIEW_TRUST_TOTAL"])
        updated = datetime.date.fromisoformat(env["REVIEW_TRUST_UPDATED"])
    except (KeyError, ValueError):
        return False, "no measurement recorded"
    age = (datetime.date.today() - updated).days
    share = f"{passed} of {total} approvals judged right ({passed * 100 / total:.1f}%)" if total else "no samples"
    if total < rule["min_samples"]:
        return False, f"{share}; needs at least {rule['min_samples']} samples"
    if age > rule["max_age_days"]:
        return False, f"{share}; measured {age} days ago (limit {rule['max_age_days']})"
    if passed * 100 < total * rule["floor_percent"]:
        return False, f"{share}; the floor is {rule['floor_percent']}%"
    return True, f"{share}; floor {rule['floor_percent']}%, measured {age} days ago"


def table(result):
    lines = [f"**{result['title']}**", "", "| Agent condition | Result | Detail |", "|---|---|---|"]
    for r in result["rows"]:
        lines.append(f"| {r['name']} | {'pass' if r['ok'] else 'not met'} | {r['detail']} |")
    lines += ["", "A pull request may also merge when a person with write access approves the current "
              "commit. GitHub's own branch rules check the rest: green checks, resolved threads "
              "and the merge queue."]
    return "\n".join(lines)


def post(repo, result, sha, final):
    passed = result["verdict"] == "pass"
    body = {"name": CHECK_NAME, "head_sha": sha,
            "output": {"title": result["title"], "summary": table(result)}}
    if passed:
        body.update(status="completed", conclusion="success")
    elif final:
        body.update(status="completed", conclusion="failure")
    else:
        body.update(status="in_progress")
    # GitHub reads the newest run of a name. Update it while it is still open; once it has finished,
    # a change of verdict starts a new run, so an earlier pass can be taken back.
    existing = gh(f"repos/{repo}/commits/{sha}/check-runs?check_name={CHECK_NAME}&filter=latest", ok_fail=True)
    mine = [c for c in (existing or {}).get("check_runs", []) if c["app"]["slug"] == "github-actions"]
    current = max(mine, key=lambda c: c["id"]) if mine else None
    still_open = current and current["status"] != "completed"
    same_pass = current and current.get("conclusion") == "success" and passed
    if still_open or same_pass:
        body.pop("head_sha")
        gh(f"repos/{repo}/check-runs/{current['id']}", "PATCH", body)
    else:
        gh(f"repos/{repo}/check-runs", "POST", body)
    if final:
        return
    text = MARKER + "\n### Merge policy\n\n" + table(result) + f"\n\n<sub>Checked commit `{sha[:7]}`.</sub>"
    for c in pages(f"repos/{repo}/issues/{result['number']}/comments"):
        if MARKER in (c.get("body") or ""):
            gh(f"repos/{repo}/issues/comments/{c['id']}", "PATCH", {"body": text})
            return
    gh(f"repos/{repo}/issues/{result['number']}/comments", "POST", {"body": text})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", required=True, type=int)
    ap.add_argument("--sha", help="commit to report on (default: the pull request head)")
    ap.add_argument("--policy", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "automerge.json"))
    ap.add_argument("--post", action="store_true")
    ap.add_argument("--final", action="store_true", help="merge-queue check: finish as pass or fail")
    a = ap.parse_args()
    policy = json.load(open(a.policy))
    result = evaluate(a.repo, a.pr, policy, os.environ)
    print(table(result))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        open(summary, "a").write(f"## Pull request #{a.pr}\n\n" + table(result) + "\n")
    if a.post:
        post(a.repo, result, a.sha or result["head"], a.final)
    if a.final and result["verdict"] != "pass":
        sys.exit(1)


if __name__ == "__main__":
    main()

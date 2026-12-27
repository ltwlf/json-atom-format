"""Choose at most one bounded assignment. Never put issue text in job outputs."""

from datetime import datetime, timezone
import json
import os
import re
from http.client import HTTPSConnection
from pathlib import Path


def api(path):
    repo = os.environ["GITHUB_REPOSITORY"]
    if (
        not re.fullmatch(r"[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+", repo)
        or not re.fullmatch(r"[a-zA-Z0-9_./?&=-]+", path)
        or ".." in path
        or path.startswith("/")
    ):
        raise ValueError("Invalid repository route")
    client = HTTPSConnection("api.github.com", timeout=45)
    try:
        client.request(
            "GET",
            f"/repos/{repo}/{path}",
            headers={
                "User-Agent": "weekly-maintainer",
                "Content-Type": "application/json",
                "Authorization": "Bearer " + os.environ["GH_TOKEN"],
            },
        )
        response = client.getresponse()
        if response.status != 200:
            raise RuntimeError(f"GitHub returned {response.status}")
        return json.load(response)
    finally:
        client.close()


# Only identifiers enter Actions history. Never download an agent artifact or
# interpolate issue titles, branch names, PR bodies or failure text into a job.
MARKER = "weekly-attempt-"
KEY = re.compile(
    r"(?:feature-[a-z0-9-]{3,48}|issue-[1-9][0-9]*|repair-[1-9][0-9]*-[0-9a-f]{40})"
)


def task_key(task):
    return task.replace("feature ", "feature-", 1)


def attempts(config):
    branch = config["branch"]
    runs = api(
        "actions/workflows/weekly-maintainer.lock.yml/runs?"
        f"event=schedule&branch={branch}&per_page=13"
    )["workflow_runs"]
    seen = {}
    for run in runs:
        if (
            run["event"] != "schedule"
            or run["head_branch"] != branch
            or (run.get("head_repository") or {}).get("full_name") != config["repo"]
            or str(run["id"]) == os.environ.get("GITHUB_RUN_ID")
        ):
            continue
        run_id = int(run["id"])
        artifacts = api(f"actions/runs/{run_id}/artifacts?per_page=100")
        if artifacts["total_count"] > len(artifacts["artifacts"]):
            raise RuntimeError("Incomplete assignment history")
        for artifact in artifacts["artifacts"]:
            name = artifact["name"]
            if not name.startswith(MARKER) or artifact["expired"]:
                continue
            key = name[len(MARKER) :]
            if KEY.fullmatch(key):
                created = datetime.fromisoformat(
                    artifact["created_at"].replace("Z", "+00:00")
                )
                if (
                    created.isocalendar()[:2]
                    == datetime.now(timezone.utc).isocalendar()[:2]
                ):
                    seen["week-reserved"] = "run " + str(run_id)
                result = run["conclusion"] or "pending"
                if result not in {"success", "failure", "cancelled", "timed_out"}:
                    result = "unconfirmed"
                seen.setdefault(key, f"run {run_id} ({result})")
    return seen


def assignment(conf, seen):
    if (
        "week-reserved" in seen
        or api("commits/main")["sha"] != os.environ["GITHUB_SHA"]
    ):
        return None
    for page in range(1, 11):
        pulls = api(f"pulls?state=all&per_page=100&page={page}")
        for p in pulls:
            if p["user"]["id"] != 41898282:
                continue
            if p["state"] == "open":
                return None
            for key in conf["features"]:
                if key in p["title"].lower():
                    seen["feature-" + key] = "PR #" + str(int(p["number"]))
        if len(pulls) < 100:
            break
    else:
        return None
    return next(
        (
            "feature " + key
            for key in conf["features"]
            if "feature-" + key not in seen
            and not Path("fixtures", key + ".json").exists()
        ),
        None,
    )


def credit_available():
    return (
        os.environ.get("CREDIT_STATUS") == "under_budget"
        and os.environ.get("CREDIT_EXCEEDED") == "false"
    )


def main():
    conf = json.loads(Path(__file__).with_name("profile.json").read_text())
    repo = os.environ["GITHUB_REPOSITORY"]
    ref = os.environ["GITHUB_REF"]
    if repo != conf["repo"] or ref != "refs/heads/" + conf["branch"]:
        raise RuntimeError(
            "Repository or default branch does not match the reviewed profile"
        )
    seen = attempts(conf)
    task = assignment(conf, seen)
    active = (
        os.environ.get("ENABLED") == "true"
        and os.environ["GITHUB_EVENT_NAME"] == "schedule"
        and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
        and credit_available()
        and bool(task)
    )
    report = f"### Weekly maintenance\n\n{task or 'No eligible assignment'}\n\nAgent enabled for this run: {active}"
    report += "\n\n### Task history\n"
    for key, source in sorted(seen.items())[:250]:
        report += f"\n- `{key}` — {source}"
    print(report)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print(report, file=out)
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        if active:
            key = task_key(task)
            Path(os.environ["RUNNER_TEMP"], "weekly-task.txt").write_text(key)
            print("marker=" + MARKER + key, file=out)
        print("go=" + ("yes" if active else "no"), file=out)
        print("subject=" + (task or "none"), file=out)


if __name__ == "__main__":
    main()

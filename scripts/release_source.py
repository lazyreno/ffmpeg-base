"""Select a trusted build and bind its exact set of SDK artifacts to the release."""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import sleep

ROOT = Path(__file__).resolve().parents[1]


def config():
    return json.loads((ROOT / "config/sdk-version.json").read_text())


def expected():
    platforms = json.loads((ROOT / "config/platform-matrix.json").read_text())["platforms"]
    sdk = config()
    return {f"ffmpeg-sdk-{sdk['ffmpegVersion']}-v{sdk['sdkVersion']}-{p['key']}.tar"
            for p in platforms if p["enabled"]}


def api(path, key=None):
    """Retry read failures. A failed lookup must never trigger a rebuild."""
    url = f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}"
    for attempt in range(3):
        try:
            if key is None:
                return json.loads(subprocess.check_output(["gh", "api", url]))
            pages = json.loads(subprocess.check_output(["gh", "api", "--paginate", "--slurp", url]))
            return [item for page in pages for item in (page[key] if key else page)]
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            if attempt == 2:
                raise
            sleep(2 ** attempt)


def check_tag():
    tag = os.environ["GITHUB_REF_NAME"]
    if tag != "v" + config()["sdkVersion"]:
        raise ValueError("release tag must match sdkVersion")
    if api(f"commits/refs/tags/{tag}")["sha"] != os.environ["GITHUB_SHA"]:
        raise ValueError(f"Tag no longer points to this build: {tag}")
    if any(r["tag_name"] == tag for r in api("releases?per_page=100", "")):
        raise ValueError(f"Release already exists: {tag}")


def trusted(run, branch="main"):
    repo = os.environ["GITHUB_REPOSITORY"]
    return (run["event"] in ("push", "workflow_dispatch") and run["head_branch"] == branch
            and run["repository"]["full_name"] == repo == run["head_repository"]["full_name"]
            and run["head_sha"] == os.environ["GITHUB_SHA"]
            and repo + "/" + run["path"] == os.environ["GITHUB_WORKFLOW_REF"].split("@")[0])


def artifacts(run_id, *, completed=None, recording=False):
    targets = expected()
    # The REST listing can lag the final upload. Never retry a digest mismatch.
    for delay in (0, 3, 9):
        if delay:
            sleep(delay)
        items = [a for a in api(f"actions/runs/{run_id}/artifacts?per_page=100", "artifacts")
                 if a["name"] in targets]
        if not recording or len(items) >= len(targets):
            break
    # An entirely removed set is expected only after retention has elapsed.
    if not items and completed and completed + timedelta(days=30) <= datetime.now(timezone.utc):
        return []
    if not targets or len(items) != len(targets) or {a["name"] for a in items} != targets:
        raise ValueError(f"Missing or duplicate SDK artifacts in run {run_id}")
    if completed and all(a["expired"] for a in items):
        return []
    if len({a["id"] for a in items}) != len(targets):
        raise ValueError("Duplicate SDK artifact IDs")
    for a in items:
        owner = a["workflow_run"]
        if (a["expired"] or owner["id"] != run_id or owner["head_sha"] != os.environ["GITHUB_SHA"]
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", a["digest"] or "")):
            raise ValueError(f"Invalid SDK artifact {a['name']} in run {run_id}")
    return sorted(items, key=lambda a: a["name"])


def runs(branch):
    workflow = os.environ["GITHUB_WORKFLOW_REF"].split("@")[0].split("/")[-1]
    path = f"actions/workflows/{workflow}/runs?branch={branch}&head_sha={os.environ['GITHUB_SHA']}&per_page=100"
    return [r for r in api(path, "workflow_runs") if trusted(r, branch)]


def published_first():
    # A Tag can acquire the SHA lock first. Only suppress a redundant automatic
    # main build after that exact Tag built, attested and published its own SDK.
    tag = "v" + config()["sdkVersion"]
    for run in runs(tag):
        if run["event"] != "push" or run["status"] != "completed" or run["conclusion"] != "success":
            continue
        jobs = api(f"actions/runs/{run['id']}/jobs?per_page=100", "jobs")
        if {"attest-sdk", "publish-release"} <= {j["name"] for j in jobs if j["conclusion"] == "success"}:
            return True
    return False


def select():
    # Same-SHA workflows are serialized. A pending main run cannot acquire
    # the lock until this Tag finishes. Recheck brief API propagation delays.
    previous_id = None
    for attempt in range(4):
        eligible = [r for r in runs("main") if r["status"] not in ("pending", "queued")]
        run = max(eligible, key=lambda r: r["id"], default=None)
        if previous_id and (run is None or run["id"] < previous_id):
            raise ValueError("Main build disappeared during lookup")
        if run is None:
            if attempt:
                return None
            sleep(5)
            continue
        previous_id = run["id"]
        if run["status"] != "completed":
            sleep(5)
            continue
        if run["conclusion"] != "success":
            raise ValueError(f"Main run {run['id']} did not pass. Resolve it before publishing.")
        updated = datetime.fromisoformat(run["updated_at"].replace("Z", "+00:00"))
        return run["id"] if artifacts(run["id"], completed=updated) else None
    raise TimeoutError("Main build still active. Retry after it completes.")


def receipt(run_id, *, recording=False):
    # Recreate this file from GitHub metadata at promotion, never from downloaded SDK code.
    items = artifacts(run_id, recording=recording)
    data = {"repository": os.environ["GITHUB_REPOSITORY"], "commit": os.environ["GITHUB_SHA"],
            "run": run_id, "sdkVersion": config()["sdkVersion"],
            "artifacts": [{k: a[k] for k in ("name", "id", "digest")} for a in items]}
    Path("sdk-artifacts.json").write_text(json.dumps(data, sort_keys=True) + "\n")
    return ",".join(str(a["id"]) for a in items)


def check_download():
    # download-artifact can warn and continue when only some requested IDs exist.
    root = Path("staged-transfer")
    files = expected()
    if {p.name for p in root.iterdir()} != files:
        raise ValueError("Downloaded SDK set does not match the release matrix")
    for name in files:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Invalid SDK download: {path}")


def main():
    mode = sys.argv[1]
    if mode == "downloaded":
        check_download()
        return
    if mode == "record":
        receipt(int(os.environ["GITHUB_RUN_ID"]), recording=True)
        return
    if mode == "main":
        if published_first():
            print("Already built, verified and published by the Tag workflow.")
            with open(os.environ["GITHUB_OUTPUT"], "a") as output:
                print("source=published", file=output)
        return
    check_tag()
    if mode == "guard":
        return
    if mode == "select":
        run = select()
        print(f"Reusing main run {run}" if run else "No retained candidate. Building from Tag.")
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print(f"source={run or ''}", file=output)
    elif mode == "verify":
        run = int(os.environ["SOURCE_RUN"])
        ref = os.environ["GITHUB_REF"]
        if run != int(os.environ["GITHUB_RUN_ID"]):
            candidate = api(f"actions/runs/{run}")
            if not trusted(candidate) or candidate["status"] != "completed" or candidate["conclusion"] != "success":
                raise ValueError(f"Run {run} no longer qualifies for release")
            ref = "refs/heads/main"
        ids = receipt(run)
        verify = ["gh", "attestation", "verify", "sdk-artifacts.json",
                  "--repo", os.environ["GITHUB_REPOSITORY"], "--source-ref", ref,
                  "--source-digest", os.environ["GITHUB_SHA"], "--deny-self-hosted-runners",
                  "--signer-workflow", os.environ["GITHUB_WORKFLOW_REF"].split("@")[0]]
        # A fresh proof may take a moment to become queryable. Keep the same inputs.
        for attempt in range(3):
            try:
                subprocess.run(verify, check=True)
                break
            except subprocess.CalledProcessError:
                if attempt == 2:
                    raise
                sleep(5 * (attempt + 1))
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print(f"ids={ids}", file=output)
    else:
        raise ValueError(mode)


if __name__ == "__main__":
    main()

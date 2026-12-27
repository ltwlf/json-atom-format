"""Bind a single added JSON example to the tested commit."""

import os
import re
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def git(*args):
    return subprocess.check_output(
        ["git", "-c", "core.fsmonitor=false", *args], timeout=45
    )


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate JSON member")
    return dict(pairs)


def validate(name, data):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(data) > 65536:
        raise ValueError("Invalid fixture path or size")
    f = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    json.dumps(f, allow_nan=False)
    delta = f["delta"]
    if (
        f["name"] != name
        or type(f["level"]) is not int
        or f["level"] not in (1, 2)
        or not isinstance(f["description"], str)
        or not f["description"].strip()
        or not {"source", "target"} <= f.keys()
        or delta["format"] != "json-atom"
        or type(delta["version"]) is not int
        or delta["version"] != 1
    ):
        raise ValueError("Invalid fixture envelope")


def conformance(head):
    root = Path(os.environ["RUNNER_TEMP"]) / "interop"
    ts = root / "ts"
    target = ts / "tests/__fixtures__/json-atom"
    for p in target.glob("*.json"):
        p.unlink()
    files = git("ls-tree", "-rz", head, "--", "fixtures/").split(b"\0")[:-1]
    count = 0
    for entry in files:
        meta, path = entry.decode().split("\t", 1)
        if path == "fixtures/README.md":
            continue
        if not meta.startswith("100644 blob ") or not re.fullmatch(
            r"fixtures/[a-z0-9-]+\.json", path
        ):
            raise ValueError("Only ordinary fixture JSON files are supported")
        data = git("show", head + ":" + path)
        validate(Path(path).stem, data)
        (target / Path(path).name).write_bytes(data)
        count += 1
    if count < 16:
        raise ValueError("Missing protocol coverage")
    subprocess.run(
        ["node", "scripts/check-interop.mjs"],
        cwd=ts,
        check=True,
        timeout=120,
        env={
            "PATH": os.environ["PATH"],
            "JSON_ATOM_PYTHON": sys.executable,
            "JSON_ATOM_PY_SOURCE": str(root / "py/src"),
        },
    )


def policy(base, head, task, conf):
    key = task.removeprefix("feature ")
    if task != "feature " + key or key not in conf["features"]:
        raise ValueError("Unknown task")
    path = "fixtures/" + key + ".json"
    if (
        git("diff", "--no-renames", "--name-status", "-z", base, head)
        != b"A\0" + path.encode() + b"\0"
    ):
        raise ValueError("Only the selected new example may change")
    data = git("show", head + ":" + path)
    validate(key, data)
    f = json.loads(data)
    if f["level"] != 2 or f["source"] == f["target"] or not f["delta"]["operations"]:
        raise ValueError("Expected a reversible example with a change")


def bind_bundle(root, base, head):
    if git("show", "-s", "--format=%P", head).decode().strip() != base:
        raise ValueError("Expected one commit directly on the trusted base")
    bundles = list(root.glob("aw-*.bundle"))
    patches = list(root.glob("aw-*.patch"))
    if len(bundles) != 1 or patches != [bundles[0].with_suffix(".patch")]:
        raise ValueError("Expected one matching Git bundle and policy patch")
    for artifact in [*bundles, *patches]:
        if (
            artifact.is_symlink()
            or not artifact.is_file()
            or artifact.stat().st_uid != os.getuid()
            or artifact.stat().st_mode & 0o022
        ):
            raise ValueError("Unexpected artifact type or ownership")
    refs = git("bundle", "list-heads", str(bundles[0])).decode().splitlines()
    if len(refs) != 1 or refs[0].split()[0] != head:
        raise ValueError("Proposed commit differs from tested checkout")
    # gh-aw writes a companion format-patch for file policy, even in bundle
    # mode. Reconstruct its tree without changing the checkout or real index.
    with tempfile.TemporaryDirectory() as folder:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(folder) / "index"))

        def indexed(*args):
            return subprocess.check_output(
                ["git", "-c", "core.fsmonitor=false", *args], env=env, timeout=45
            )

        indexed("read-tree", base)
        indexed("apply", "--cached", "--whitespace=nowarn", "--", str(patches[0]))
        if indexed("write-tree") != git("rev-parse", head + "^{tree}"):
            raise ValueError("Policy patch differs from tested checkout")


def main():
    conf = json.loads(Path(__file__).with_name("profile.json").read_text())
    base = os.environ["GITHUB_SHA"]
    head = git("rev-parse", "HEAD").decode().strip()
    if os.environ["HAS_PATCH"] == "false":
        if head != base:
            raise ValueError("Unexpected commit without a patch")
        print("No draft patch requested")
        return
    if os.environ["SUBJECT"].startswith("answer issue #"):
        raise ValueError("A question cannot authorize a draft")
    if head == base or git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("Expected a clean local commit")
    # gh-aw stages artifacts below the runner's shared temporary directory.
    root = Path(tempfile.gettempdir()) / "gh-aw"
    if root.is_symlink() or root.stat().st_uid != os.getuid():
        raise ValueError("Expected runner-owned artifact directory")
    bind_bundle(root, base, head)
    policy(base, head, os.environ["SUBJECT"], conf)
    conformance(head)


if __name__ == "__main__":
    if sys.argv[1:] == ["--conformance"]:
        conformance("HEAD")
    else:
        main()

#!/usr/bin/env python3
"""Select RPMs affected by a push or PR; manual runs may request a set."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "scripts"))
import fedoralib  # noqa: E402

names = sorted(p.parent.name for p in (root / "packages").glob("*/*.spec"))
# Recipes marked "# aurora-builder: heavy" (Firefox: about three hours) build
# only when a manual run names them; the source tracker dispatches that run
# on its proposal, and a merge commit keeps it publishable.
heavy = {n for n in names
         if "# aurora-builder: heavy" in (root / "packages" / n / (n + ".spec")).read_text().splitlines()}
event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
requested = event.get("inputs", {}).get("packages", "").split()
event_name = os.environ["GITHUB_EVENT_NAME"]
before = (event.get("pull_request", {}).get("base", {}).get("sha", "")
          if event_name == "pull_request" else event.get("before", ""))
if event_name == "pull_request":
    # GITHUB_SHA is the test merge of the head into the current base, so its
    # first parent is the base as merged. pull_request.base.sha can be older
    # (a reopened or long-open PR), which would count every later main change.
    try:
        before = subprocess.check_output(
            ["git", "rev-parse", os.environ["GITHUB_SHA"] + "^1"], cwd=root, text=True).strip()
    except subprocess.CalledProcessError:
        pass


def last_main_build(sha):
    """The commit of the newest successful main push build that sha descends from, or None.

    GitHub keeps one pending run per concurrency group, and a newer push cancels
    the older pending one, so a push can't rely on the run for its own parent
    having built anything. A failed run doesn't count either: the next one
    builds its packages again.
    """
    repository = os.environ.get("GITHUB_REPOSITORY", "")

    def api(path):
        return json.loads(subprocess.check_output([str(root / "scripts/gh-retry"), "api", path], cwd=root, text=True))

    try:
        runs = api(f"repos/{repository}/actions/workflows/rpms.yml/runs"
                   "?branch=main&event=push&per_page=100")["workflow_runs"]
        # Main runs wait for each other, so this one often starts seconds after
        # the previous one ended, while the list still shows that as running.
        # Ask for such a run by its number until its result is there.
        for run in runs:
            waited = 0
            while (run.get("status") in ("in_progress", "completed") and not run.get("conclusion")
                   and str(run.get("id")) != os.environ.get("GITHUB_RUN_ID") and waited < 60):
                if waited:
                    time.sleep(5)
                waited += 5
                run.update(api(f"repos/{repository}/actions/runs/{run['id']}"))
        runs = [run for run in runs if run.get("conclusion") == "success"]
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError) as error:
        print(f"ci-plan: can't list the main builds ({error}); building every package", file=sys.stderr)
        return None
    for run in sorted(runs, key=lambda run: run.get("created_at", ""), reverse=True):
        head = run.get("head_sha", "")
        if not head or head == sha:
            continue
        if subprocess.run(["git", "merge-base", "--is-ancestor", head, sha], cwd=root,
                          stderr=subprocess.DEVNULL).returncode == 0:
            print(f"ci-plan: building what changed since run {run.get('id')} ({head})", file=sys.stderr)
            return head
        print(f"ci-plan: the last main build {head} isn't in this history; building every package",
              file=sys.stderr)
        return None
    print("ci-plan: no successful main build; building every package", file=sys.stderr)
    return None


if event_name == "push" and not requested:
    before = last_main_build(os.environ["GITHUB_SHA"]) or ""
if requested:
    unknown = sorted(set(requested) - set(names))
    if unknown:
        raise SystemExit(f"Unknown requested package: {' '.join(unknown)}")
    result = sorted(set(requested))
elif event_name not in ("push", "pull_request") or not before.strip("0"):
    result = names
else:
    paths = subprocess.check_output([
        "git", "diff", "--name-only", before, os.environ["GITHUB_SHA"],
    ], cwd=root, text=True).splitlines()
    if {"scripts/test-graphics-upgrade", "scripts/test-fex-overlay-upgrade"} & set(paths):
        paths.extend(f"packages/{name}/{name}.spec" for name in
                     ("mesa-aurora", "mesa-aurora-fex-guest", "aurora-flatpak-gl") if name in names)
    if "sources.json" in paths:
        previous = json.loads(subprocess.check_output(
            ["git", "show", before + ":sources.json"], cwd=root, text=True))
        current = json.loads((root / "sources.json").read_text())
        changed = {key for key in previous.keys() | current.keys()
                   if previous.get(key) != current.get(key)}
        if changed <= set(names):
            paths.remove("sources.json")
            paths.extend(f"packages/{name}/{name}.spec" for name in sorted(changed))
    if (set(fedoralib.SHARED) | {"sources.json"}) & set(paths):
        result = names
    else:
        result = sorted({p.split("/")[1] for p in paths
                         if p.startswith("packages/") and p.split("/")[1] in names})
# Pull requests and pushes to main build what changed, plus every recipe that
# BuildRequires one of those packages' outputs; both Fedora 44 and Fedora 45
# publish incrementally against their newest testing snapshot. A manual run
# without a list (or a shared-tooling change / missing main build baseline)
# selects the complete non-heavy set ("full").
if event_name in ("push", "pull_request") and not requested and set(result) != set(names):
    import re
    output = {}
    for name in names:
        text = (root / "packages" / name / (name + ".spec")).read_text()
        output[name] = name
        for m in re.finditer(r"^%package\s+(-n\s+)?(\S+)", text, re.M):
            output[m.group(2) if m.group(1) else name + "-" + m.group(2)] = name
    requires = {}
    for name in names:
        text = (root / "packages" / name / (name + ".spec")).read_text()
        for line in text.splitlines():
            if line.startswith("BuildRequires:"):
                for token in re.split(r"[\s,]+", line.split(":", 1)[1]):
                    owner = output.get(re.sub(r"\(.*", "", token))
                    if owner and owner != name:
                        requires.setdefault(owner, set()).add(name)
    selected = set(result)
    pending = list(selected)
    while pending:
        for dependent in requires.get(pending.pop(), ()):
            if dependent not in selected:
                selected.add(dependent)
                pending.append(dependent)
    result = sorted(selected)
if not requested:
    result = [n for n in result if n not in heavy]
full = (not requested and event_name not in ("push", "pull_request")) or set(result) >= set(names) - heavy

print("full=" + ("true" if full else "false"))
# Recipes that ship x86 code (for FEX guests) declare an x86_64 builder.
x86 = {n for n in names
       if "# aurora-builder: x86_64" in (root / "packages" / n / (n + ".spec")).read_text().splitlines()}
print("packages=" + json.dumps([n for n in result if n not in x86 | heavy]))
print("x86_packages=" + json.dumps([n for n in result if n in x86]))
print("heavy_packages=" + json.dumps([n for n in result if n in heavy]))

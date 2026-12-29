"""Bind the two registry uploads to one approved GitHub release and its tested SDK."""
import base64
from hashlib import sha256, sha512
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import HTTPError
from urllib.request import urlopen

from driver_preview import contents, STEM
from release_compare import PREVIEWS, sdk_archive

REPO = "RattleSQL/RattleSQL"
OWNER = 6163085  # GitHub account that approved PyPI deployments before the release gate.
TAG = re.compile(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
SDK = STEM + ".tar.gz"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def facts(release):
    tag, revision = release["tag_name"], release["target_commitish"]
    require(TAG.fullmatch(tag) and re.fullmatch("[0-9a-f]{64}", revision), "invalid stable tag or target")
    require(not release["draft"] and not release["prerelease"] and release["published_at"], "not a published release")
    asset, = (a for a in release["assets"] if a["name"] == SDK)
    require(asset["state"] == "uploaded" and re.fullmatch("sha256:[0-9a-f]{64}", asset["digest"]), "invalid SDK")
    digest = asset["digest"][7:]
    if tag in PREVIEWS:
        require(digest == PREVIEWS[tag][1], "SDK differs from its historical pin")
    return dict(tag=tag, revision=revision, release=release["id"], sdk=digest)


def public(tag):
    require(TAG.fullmatch(tag), "invalid tag")
    release = json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/releases/tags/{tag}"]))
    record = facts(release)
    require(record["tag"] == tag, "release tag changed")
    subprocess.run(["git", "fetch", "--no-tags", "origin", f"refs/tags/{tag}"], check=True)
    commit = subprocess.check_output(["git", "rev-parse", "FETCH_HEAD^{commit}"], text=True).strip()
    require(commit == record["revision"], "release target and tag differ")
    subprocess.run(["git", "merge-base", "--is-ancestor", commit, "origin/main"], check=True)
    return record


def prepare(tag, folder):
    record = public(tag)
    if os.environ["GITHUB_EVENT_NAME"] == "release":
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        require(event["action"] == "published" and event["sender"]["id"] == OWNER, "owner publication required")
        require(record["revision"] == os.environ["GITHUB_SHA"] and facts(event["release"]) == record,
                "release changed after approval")
    archive = sdk_archive(tag, record["sdk"])
    checksum = subprocess.check_output(["gh", "release", "download", tag, "-R", REPO, "-p", SDK + ".sha256", "-O", "-"])
    require(checksum == f"{record['sdk']}  {SDK}\n".encode(), "release checksum mismatch")
    entries = list(contents(archive, STEM))
    files = dict(entries)
    require(len(files) == len(entries), "duplicate SDK file")
    manifest = files.pop("SHA256SUMS")
    expected = "".join(f"{sha256(v).hexdigest()}  {k}\n" for k, v in sorted(files.items()))
    require(manifest == expected.encode(), "SDK manifest mismatch")
    wheel, = (data for name, data in files.items() if name.endswith(".whl"))
    folder.mkdir()
    (folder / "release.json").write_text(json.dumps(record) + "\n")
    Path(os.environ["RUNNER_TEMP"], "source.whl").write_bytes(wheel)
    print(f"Verified {tag} SDK {record['sdk']}")


def filename(registry, version):
    suffix = {"npm": ".tgz", "pypi": "-py3-none-manylinux_2_34_x86_64.whl"}[registry]
    return f"rattlesql-{version}{suffix}"


def matches(registry, data, package):
    if registry == "npm":
        return data["dist"]["integrity"] == "sha512-" + base64.b64encode(sha512(package.read_bytes()).digest()).decode()
    return [(file["filename"], file["digests"]["sha256"]) for file in data["urls"]] == [
        (package.name, sha256(package.read_bytes()).hexdigest())]


def exists(registry, version, package):
    url = {"npm": f"https://registry.npmjs.org/rattlesql/{version}",
           "pypi": f"https://pypi.org/pypi/RattleSQL/{version}/json"}[registry]
    try:
        with urlopen(url, timeout=30) as response:
            data = json.load(response)
    except HTTPError as error:
        if error.code == 404:
            return False
        raise
    require(matches(registry, data, package), f"published {registry} file differs, investigate")
    print(f"{package.name} already public with identical bytes")
    return True


def approved(run, record):
    require(run["path"] == ".github/workflows/distribute.yml" and run["conclusion"] == "success"
            and run["head_repository"]["full_name"] == REPO, "unexpected producing workflow")
    if run["event"] == "workflow_dispatch":
        require(run["head_branch"] == "main", "rehearse only from main")
        return False
    require(run["event"] == "release" and run["actor"]["id"] == OWNER
            and run["head_sha"] == record["revision"], "missing owner approval for this commit")
    return True


def verify(registry, folder):
    # Run on main without OIDC. Never run any code from the downloaded artifact.
    run = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["workflow_run"]
    record = json.loads((folder / "release.json").read_text())
    publish = approved(run, record)
    tag = record["tag"]
    require(record == public(tag), "release changed since the package tests")
    version = tag[1:]
    package = folder / filename(registry, version)
    require(package.is_file() and not package.is_symlink(), "missing package")
    digest = sha256(package.read_bytes()).hexdigest()
    present = exists(registry, version, package)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        print(f"file={package.name}", f"digest={digest}", f"publish={str(publish and not present).lower()}",
              sep="\n", file=output)
    print(digest, package.name)


if __name__ == "__main__":
    command, value, path = sys.argv[1:]
    {"prepare": prepare, "verify": verify}[command](value, Path(path))

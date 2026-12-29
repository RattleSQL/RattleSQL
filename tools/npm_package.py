"""Prepare a registry tarball from a digest-pinned public SDK, without compiling."""
import argparse
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import subprocess
import tarfile
from tempfile import TemporaryDirectory

from driver_preview import contents, STEM
from node_corpus import consumer
from package import ROOT, inspect_library, write_archive
from release_compare import PREVIEWS, sdk_archive


def unpack(data):
    files = {}
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            name = PurePosixPath(member.name).relative_to("package")
            if (not member.isfile() or ".." in name.parts or member.name != f"package/{name}"
                    or str(name) in files):
                raise ValueError(f"unexpected npm entry {member.name}")
            files[str(name)] = archive.extractfile(member).read()
    return files


def registry_files(files, tag, version):
    manifest = json.loads(files["package.json"])
    if (manifest.get("name") != "rattlesql" or manifest.get("private") is not True
            or manifest.get("main") != "index.js" or manifest.get("types") != "index.d.ts"
            or manifest.get("os") != ["linux"] or manifest.get("cpu") != ["x64"]
            or manifest.get("engines") != {"node": ">=22"}
            or set(manifest) != {"name", "version", "private", "description", "main", "types",
                                 "engines", "os", "cpu", "license"}):
        raise ValueError("review the SDK's private package metadata before publication")
    expected = {"index.js", "index.d.ts", "bridge.node", "librattlesql.so", "package.json",
                "README.md", "LICENSE", "LICENSE-APACHE"}
    if {name for name in files if not name.startswith("third_party/")} != expected:
        raise ValueError("unexpected SDK package payload")
    del manifest["private"]
    manifest.update(version=version, libc=["glibc"], homepage="https://rattlesql.dev",
                    repository={"type": "git", "url": "git+https://github.com/RattleSQL/RattleSQL.git",
                                "directory": "bindings/node"})
    readme = (ROOT / "bindings/node/npm.md").read_text().replace("/blob/main/", f"/blob/{tag}/")
    return {**files, "package.json": (json.dumps(manifest, indent=2) + "\n").encode(),
            "README.md": readme.encode()}


def verify(app, archive, files, snapshot):
    if unpack(archive.read_bytes()) != files:
        raise ValueError("registry tarball differs from expected files")
    env = dict(os.environ, TMPDIR=str(app))
    for key in ("NODE_OPTIONS", "NODE_PATH", "LD_LIBRARY_PATH", "RATTLESQL_LIB"):
        env.pop(key, None)
    (app / "package.json").write_text('{"private":true}')
    subprocess.run(["npm", "install", "--offline", "--ignore-scripts", "--no-fund", "--no-audit",
                    "--no-update-notifier", "--no-save", archive], cwd=app, check=True, env=env, timeout=90)
    package = app / "node_modules/rattlesql"
    for name, data in files.items():
        if (package / name).read_bytes() != data:
            raise ValueError(f"installed file changed: {name}")
    inspect_library(package / "bridge.node", node=True)
    inspect_library(package / "librattlesql.so")
    example, = re.findall(r"^```js\n(.*?)^```$", files["README.md"].decode(), re.M | re.S)
    output = subprocess.check_output(["node", "-e", example], text=True, cwd=app, env=env, timeout=30)
    if output.splitlines() != ["[ 'id', 'name' ]", "[ [ 128n, 'Titan' ] ]"]:
        raise ValueError(f"unexpected npm example result: {output}")
    path = app / "moons.db"
    path.write_bytes(snapshot)
    compare = consumer(app, env)
    sql = "SELECT id, planet FROM moons WHERE name=? ORDER BY id"
    with closing(sqlite3.connect(path.as_uri() + "?immutable=1&mode=ro", uri=True)) as db:
        for name in ("Io", "Europa", "Titan", "Triton", "' OR 1=1 --"):
            compare(path, sql, db, [name])
    if path.read_bytes() != snapshot:
        raise ValueError("npm reader changed the snapshot")


def prepare(tag, dest, release=None):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("expected a stable SDK release")
    if release is None:
        if tag not in PREVIEWS:
            raise ValueError("expected a pinned SDK release")
        digest = PREVIEWS[tag][1]
    else:
        record = json.loads(release.read_text())
        if record["tag"] != tag or not re.fullmatch(r"[a-f0-9]{64}", record["sdk"]):
            raise ValueError("wrong release record")
        digest = record["sdk"]
        if tag in PREVIEWS and digest != PREVIEWS[tag][1]:
            raise ValueError("SDK differs from its historical pin")
    version = tag[1:]
    sdk = sdk_archive(tag, digest)
    data = dict(contents(sdk, STEM))
    node, = (item for name, item in data.items() if name.endswith(".tgz"))
    files = registry_files(unpack(node), tag, version)
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest) as tmp:
        archive = Path(tmp) / f"rattlesql-{version}.tgz"
        write_archive(archive, "package", files, {"bridge.node"})
        with TemporaryDirectory(prefix="rattlesql-consumer-") as app:
            verify(Path(app), archive, files, data["moons.db"])
        result = archive.replace(dest / archive.name)
    print(f"{sha256(result.read_bytes()).hexdigest()}  {result.name}")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--release", type=Path, help="SDK digest checked against the release event")
    args = parser.parse_args()
    prepare(args.tag, args.destination, args.release)

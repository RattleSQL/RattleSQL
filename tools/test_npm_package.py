"""Offline checks for the registry boundary. No downloads or npm credentials."""
from io import BytesIO
import json
import tarfile
import unittest

from npm_package import registry_files, unpack
from package import ROOT


class Package(unittest.TestCase):
    def setUp(self):
        self.files = {p: p.encode() for p in ("index.js", "index.d.ts", "bridge.node", "librattlesql.so",
                                             "README.md", "LICENSE", "LICENSE-APACHE", "third_party/test/LICENSE")}
        self.files["package.json"] = (ROOT / "bindings/node/package.json").read_bytes()

    def test_private_sdk_stays_private(self):
        before = self.files.copy()
        registry = registry_files(self.files, "v0.3.0", "0.3.0")
        self.assertEqual(self.files, before)
        self.assertEqual({name for name in before if before[name] != registry[name]}, {"README.md", "package.json"})
        package = json.loads(registry["package.json"])
        self.assertNotIn("private", package)
        self.assertEqual(package["version"], "0.3.0")
        self.assertEqual(package["repository"]["url"], "git+https://github.com/RattleSQL/RattleSQL.git")
        self.assertIn(b"/blob/v0.3.0/", registry["README.md"])

    def test_unreviewed_metadata_and_files(self):
        manifest = json.loads(self.files["package.json"])
        for change in ({"private": False}, {"name": "different"}, {"scripts": {}},
                       {"publishConfig": {}}, {"dependencies": {}}, {"cpu": ["arm64"]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                registry_files({**self.files, "package.json": json.dumps({**manifest, **change})}, "v0.3.0", "0.3.0")
        with self.assertRaises(ValueError):
            registry_files({**self.files, "writer": b""}, "v0.3.0", "0.3.0")

    def test_reject_unsafe_entries(self):
        for name in ("package/../outside", "package/index.js", "package/link", "/absolute", "package/./file"):
            data = BytesIO()
            with tarfile.open(fileobj=data, mode="w:gz") as archive:
                archive.addfile(tarfile.TarInfo("package/index.js"))
                entry = tarfile.TarInfo(name)
                if name == "package/link":
                    entry.type = tarfile.SYMTYPE
                    entry.linkname = "index.js"
                archive.addfile(entry)
            with self.subTest(name=name), self.assertRaises(ValueError):
                unpack(data.getvalue())

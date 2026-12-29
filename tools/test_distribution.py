"""Offline release checks, including both the publish and skip decisions."""
import base64
from hashlib import sha256, sha512
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import distribution as dist


class Distribution(unittest.TestCase):
    def setUp(self):
        self.asset = dict(name=dist.SDK, state="uploaded", digest="sha256:" + "a" * 64)
        self.release = dict(id=1, tag_name="v99.0.0", target_commitish="b" * 64, draft=False,
                            prerelease=False, published_at="2026-12-29", assets=[self.asset])
        self.record = dist.facts(self.release)
        self.run = dict(path=".github/workflows/distribute.yml", conclusion="success", event="release",
                        head_sha="b" * 64, head_repository=dict(full_name=dist.REPO), actor=dict(id=dist.OWNER))
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_only_stable_sdk_with_exact_target(self):
        for bad in (dict(tag_name="v0.3.0-rc.0"), dict(tag_name="v0.3.0"), dict(tag_name="v1.02.0"),
                    dict(tag_name="../0.3.0"), dict(target_commitish="main"), dict(draft=True),
                    dict(prerelease=True), dict(published_at=None), dict(assets=[]), dict(assets=[self.asset]*2),
                    dict(assets=[dict(self.asset, state="open")])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                dist.facts(self.release | bad)

    def test_event_must_match_public_sdk(self):
        path = self.folder / "event"
        env = dict(GITHUB_EVENT_NAME="release", GITHUB_EVENT_PATH=str(path), GITHUB_SHA=self.record["revision"])
        event = dict(action="published", sender=dict(id=dist.OWNER), release=self.release)
        with patch.dict(os.environ, env), patch.object(dist, "public", return_value=self.record):
            for change in (dict(sender=dict(id=1)), dict(action="created"), dict(release=dict(self.release, id=2)),
                           dict(release=dict(self.release, assets=[dict(self.asset, digest="sha256:" + "0" * 64)]))):
                path.write_text(json.dumps(event | change))
                with self.assertRaises(ValueError):
                    dist.prepare(self.record["tag"], self.folder)

    def test_reject_unrelated_or_failed_run(self):
        for change in (dict(event="push"), dict(path="other.yml"), dict(head_repository=dict(full_name="fork")),
                       dict(conclusion="failure"), dict(head_sha="a"*64), dict(actor=dict(id=1)),
                       dict(event="workflow_dispatch", head_branch="test")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                dist.approved(self.run | change, self.record)

    def test_only_new_owner_release_can_upload(self):
        event, output = self.folder / "event", self.folder / "out"
        (self.folder / "release.json").write_text(json.dumps(self.record))
        for registry in ("npm", "pypi"):
            package = self.folder / dist.filename(registry, "99.0.0")
            package.write_bytes(b"reader")
            for trigger in ("workflow_dispatch", "release"):
                event.write_text(json.dumps(dict(workflow_run=dict(self.run, event=trigger, head_branch="main"))))
                for present in (True, False):
                    output.write_text("")
                    env = dict(GITHUB_EVENT_PATH=str(event), GITHUB_OUTPUT=str(output))
                    with patch.dict(os.environ, env), patch.object(dist, "public", return_value=self.record), \
                            patch.object(dist, "exists", return_value=present):
                        dist.verify(registry, self.folder)
                    expected = "true" if trigger == "release" and not present else "false"
                    self.assertEqual(output.read_text().splitlines(), [
                        f"file={package.name}", "digest=" + sha256(b"reader").hexdigest(), f"publish={expected}"])

    def test_registry_mismatch_and_outage_block_uploads(self):
        package = self.folder / "package"
        package.write_bytes(b"reader")
        npm = dict(dist=dict(integrity="sha512-" + base64.b64encode(sha512(b"reader").digest()).decode()))
        pypi = dict(urls=[dict(filename=package.name, digests=dict(sha256=sha256(b"reader").hexdigest()))])
        for registry, data in [("npm", npm), ("pypi", pypi)]:
            self.assertTrue(dist.matches(registry, data, package))
            with patch.object(dist, "urlopen") as request:
                request.return_value.__enter__.return_value.read.return_value = json.dumps(data)
                package.write_bytes(b"different")
                with self.assertRaises(ValueError):
                    dist.exists(registry, "99.0.0", package)
                package.write_bytes(b"reader")
                request.side_effect = HTTPError("", 503, "outage", {}, None)
                with self.assertRaises(HTTPError):
                    dist.exists(registry, "99.0.0", package)
                request.side_effect = HTTPError("", 404, "absent", {}, None)
                self.assertFalse(dist.exists(registry, "99.0.0", package))

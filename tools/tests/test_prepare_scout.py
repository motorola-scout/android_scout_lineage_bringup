# SPDX-License-Identifier: Apache-2.0
"""Check ordered patch preparation without an Android checkout."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_scout as prepare


class SeriesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        repo = self.root / 'example'
        self.repo = repo
        repo.mkdir()
        prepare.git(repo, 'init', '-q')
        (repo / 'source').write_text('original\n')
        prepare.git(repo, 'add', 'source')
        prepare.git(repo, '-c', 'user.name=Scout', '-c', 'user.email=scout@localhost',
                    'commit', '-qm', 'base')
        self.pin = prepare.git(repo, 'rev-parse', 'HEAD')
        (self.root / 'manifest').mkdir()
        (self.root / 'manifest/scout.xml').write_text(
            f'<manifest><project path="example" revision="{self.pin}" /></manifest>')
        folder = self.root / 'patches/example'
        folder.mkdir(parents=True)
        for n, before, after in ((1, 'original', 'first'), (2, 'first', 'second')):
            (folder / f'{n:04d}-change.patch').write_text(
                f'--- a/source\n+++ b/source\n@@ -1 +1 @@\n-{before}\n+{after}\n')
        self.enterContext(patch.multiple(prepare, HUB=self.root, PATCHES=folder.parent,
                                         SERIES={'example': (1, 2)}, verify_vendor=lambda _: None))

    def test_dependent_hunks_and_repeat(self):
        with self.assertRaisesRegex(SystemExit, 'Patches pending'):
            prepare.prepare(self.root, False)
        self.assertEqual((self.repo / 'source').read_text(), 'original\n')
        prepare.prepare(self.root, True)
        self.assertEqual((self.repo / 'source').read_text(), 'second\n')
        prepare.prepare(self.root, False)
        self.assertEqual(prepare.git(self.repo, 'rev-parse', 'HEAD^'), self.pin)

    def test_untracked_file_is_preserved(self):
        (self.root / 'patches/example/0002-change.patch').write_text(
            '--- /dev/null\n+++ b/local\n@@ -0,0 +1 @@\n+new\n')
        (self.repo / 'local').write_text('mine\n')
        with self.assertRaises(subprocess.CalledProcessError):
            prepare.prepare(self.root, True)
        self.assertEqual(prepare.git(self.repo, 'rev-parse', 'HEAD'), self.pin)
        self.assertEqual((self.repo / 'local').read_text(), 'mine\n')

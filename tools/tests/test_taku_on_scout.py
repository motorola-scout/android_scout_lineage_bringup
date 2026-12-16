# SPDX-License-Identifier: Apache-2.0
"""Manifest merge, fork-branch prepare, and the two unowned Taku patches."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_scout as prepare
from taku.apply_unowned import apply_unowned
from taku.check_manifest import validate
from taku.contracts import load
from taku.fetch_inputs import product_filters, require_public, write_audio_stubs, write_filters, write_ime_stubs


HUB = Path(__file__).resolve().parents[2]


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _commit(repo, files, message='base'):
    repo.mkdir(parents=True, exist_ok=True)
    if not (repo / '.git').exists():
        prepare.git(repo, 'init', '-q')
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    prepare.git(repo, 'add', '.')
    prepare.git(repo, '-c', 'user.name=Scout', '-c', 'user.email=scout@localhost',
                'commit', '-qm', message)
    return prepare.git(repo, 'rev-parse', 'HEAD')


class ManifestTest(unittest.TestCase):
    def test_manifests_merge_and_match_contracts(self):
        result = validate()
        self.assertEqual(set(result['branches']), {
            'frameworks/base', 'packages/apps/Launcher3', 'packages/apps/Settings',
            'device/motorola/scout'})
        document = load()
        self.assertEqual([row['name'] for row in document['scripts']], [
            'apply-home-policy.py',
            'apply-launcher-patches.py',
            'apply-recents-patches.py',
            'apply-display-audio-patch.py',
            'apply-display-power-patch.py',
            'apply-system-uid-cli-patch.py',
            'apply-bash-getcwd-patch.py',
            'apply-localapp-install-policy.py',
            'apply-island-patches.py',
            'apply-lockscreen-patches.py',
        ])

    def test_release_series_is_still_0015_through_0017(self):
        names = [Path(item).name for item in prepare.series_patches('frameworks/base')]
        self.assertEqual([name[:4] for name in names], ['0015', '0016', '0017'])

    def test_product_makefile_stays_in_the_device_tree(self):
        self.assertFalse((HUB / 'product/lineage_scout_taku.mk').exists())
        document = load()
        self.assertEqual(document['productMakefile'],
                         'device/motorola/scout/lineage_scout_taku.mk')
        self.assertEqual(document['productVersion'], '1.4.4')
        self.assertEqual(document['updaterUri'], 'http://127.0.0.1:9/scout-taku-no-ota')
        self.assertEqual(document['platformSecurityPatch'], '2026-12-01')
        self.assertEqual(document['vendorSecurityPatch'], '2026-10-01')
        self.assertEqual(document['releaseCertificate'], 'vendor/lineage-priv/keys/releasekey')
        self.assertIn('http://127.0.0.1:9/scout-taku-no-ota',
                      (HUB / 'tools/build_server/taku.sh').read_text())
        manifest = (HUB / 'manifest/scout_taku.xml').read_text()
        self.assertNotIn('112299c', manifest)
        self.assertNotIn('dd22028', manifest)
        self.assertNotIn('path="device/lineage/sepolicy"', manifest)
        self.assertNotIn('revision="taku-on-scout"', manifest)
        document = load()
        heads = {row['path']: row['head'] for row in document['commits'] if row.get('head')}
        self.assertEqual(set(heads), {
            'frameworks/base', 'packages/apps/Launcher3', 'packages/apps/Settings',
            'device/motorola/scout'})
        for path, head in heads.items():
            self.assertIn(f'path="{path}"', manifest)
            self.assertIn(f'revision="{head}"', manifest)
        sepolicy = next(row for row in document['commits'] if row['path'] == 'device/lineage/sepolicy')
        self.assertEqual(sepolicy['pin'], 'unchanged')
        self.assertEqual(sepolicy['revision'], 'a1ff788616e92fc6c27ca51dee010c0b69004288')
        sync = (HUB / 'tools/taku/sync.sh').read_text()
        build = (HUB / 'tools/build_server/taku.sh').read_text()
        self.assertIn('--reference="$release"', sync)
        self.assertIn('SCOUT_TAKU_MIN_FREE_GB', build)
        self.assertIn('ln -s "$RELEASE_SRC/vendor/lineage-priv"', build)
        self.assertIn('fetch_inputs.py', build)


class OverrideTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / 'example'
        _commit(self.repo, {'source': 'original\n'})
        self.pin = prepare.git(self.repo, 'rev-parse', 'HEAD')
        (self.root / 'manifest').mkdir()
        (self.root / 'manifest/scout.xml').write_text(
            f'<manifest><project path="example" name="example" revision="{self.pin}" /></manifest>')
        folder = self.root / 'patches/example'
        folder.mkdir(parents=True)
        (folder / '0001-change.patch').write_text(
            '--- a/source\n+++ b/source\n@@ -1 +1 @@\n-original\n+second\n')
        self.enterContext(patch.multiple(
            prepare, HUB=self.root, PATCHES=self.root / 'patches',
            SERIES={'example': (1, 1)}, verify_vendor=lambda _root: None))

    def test_release_prepare_still_waits_for_apply(self):
        with self.assertRaisesRegex(SystemExit, 'Patches pending'):
            prepare.prepare(self.root, False)

    def test_branch_at_the_pin_must_commit_the_series_first(self):
        with self.assertRaisesRegex(SystemExit, 'still'):
            prepare.prepare(self.root, False, branch_overrides={'example'})
        self.assertEqual((self.repo / 'source').read_text(), 'original\n')

    def test_branch_with_the_series_tree_is_left_alone(self):
        (self.repo / 'source').write_text('second\n')
        prepare.git(self.repo, 'add', 'source')
        prepare.git(self.repo, '-c', 'user.name=Scout', '-c', 'user.email=scout@localhost',
                    'commit', '-qm', 'series')
        prepare.prepare(self.root, True, branch_overrides={'example'})
        self.assertEqual(prepare.git(self.repo, 'rev-parse', 'HEAD^'), self.pin)
        self.assertEqual((self.repo / 'source').read_text(), 'second\n')

    def test_branch_without_the_series_tree_is_rejected(self):
        (self.repo / 'source').write_text('other\n')
        prepare.git(self.repo, 'add', 'source')
        prepare.git(self.repo, '-c', 'user.name=Scout', '-c', 'user.email=scout@localhost',
                    'commit', '-qm', 'different')
        with self.assertRaisesRegex(SystemExit, 'hub patch tree'):
            prepare.prepare(self.root, False, branch_overrides={'example'})

    def test_unrelated_history_is_rejected(self):
        (self.root / 'manifest/scout.xml').write_text(
            '<manifest><project path="example" name="example" revision="'
            + ('a' * 40) + '" /></manifest>')
        with self.assertRaisesRegex(SystemExit, 'not an ancestor'):
            prepare.prepare(self.root, False, branch_overrides={'example'})

    def test_unknown_override_is_rejected(self):
        with self.assertRaisesRegex(SystemExit, 'Override missing'):
            prepare.prepare(self.root, False, branch_overrides={'missing'})

    def test_replacement_does_not_reapply_the_scout_series(self):
        (self.repo / 'source').write_text('other\n')
        prepare.git(self.repo, 'add', 'source')
        prepare.git(self.repo, '-c', 'user.name=Scout', '-c', 'user.email=scout@localhost',
                    'commit', '-qm', 'replaced')
        prepare.prepare(self.root, True, replacements={'example': self.pin})
        self.assertEqual((self.repo / 'source').read_text(), 'other\n')


class UnownedPatchTest(unittest.TestCase):
    def _fixture(self, bash_text, permission_texts):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        taku = root / 'taku'
        bash = root / 'external/bash'
        permission = root / 'packages/modules/Permission'
        bash_head = _commit(bash, {'builtins/common.c': bash_text})
        permission_head = _commit(permission, permission_texts)
        bash_patch = taku / 'image/bash-getcwd/bash-getcwd.patch'
        bash_patch.parent.mkdir(parents=True)
        bash_patch.write_text(
            'diff --git a/builtins/common.c b/builtins/common.c\n'
            '--- a/builtins/common.c\n+++ b/builtins/common.c\n'
            '@@ -1 +1 @@\n-before\n+after\n')
        permission_patch = taku / 'image/home/role-home.patch'
        permission_patch.parent.mkdir(parents=True)
        hunks = ['diff --git a/Home.java b/Home.java\n--- a/Home.java\n+++ b/Home.java\n'
                 '@@ -1 +1 @@\n-before-Home.java\n+after-Home.java\n',
                 'diff --git a/Assist.java b/Assist.java\n--- a/Assist.java\n+++ b/Assist.java\n'
                 '@@ -1 +1 @@\n-before-Assist.java\n+after-Assist.java\n']
        permission_patch.write_text(''.join(hunks))
        (taku / 'image/bash-getcwd/manifest.json').write_text(json.dumps({
            'schema': 'taku.bash-getcwd-patch/1',
            'upstreamCommit': bash_head,
            'patchSha256': _sha256(bash_patch),
            'files': [{
                'path': 'builtins/common.c',
                'beforeSha256': hashlib.sha256(b'before\n').hexdigest(),
                'afterSha256': hashlib.sha256(b'after\n').hexdigest(),
            }],
        }))
        (taku / 'image/home/manifest.json').write_text(json.dumps({
            'repositories': [{
                'path': 'packages/modules/Permission',
                'revision': permission_head,
                'patch': 'role-home.patch',
                'patchSha256': _sha256(permission_patch),
                'files': [{
                    'path': name,
                    'beforeSha256': hashlib.sha256(text.encode()).hexdigest(),
                    'afterSha256': hashlib.sha256(('after-' + name + '\n').encode()).hexdigest(),
                } for name, text in permission_texts.items()],
            }],
        }))
        return root, taku

    def test_apply_is_idempotent_and_refuses_a_partial_tree(self):
        texts = {'Home.java': 'before-Home.java\n', 'Assist.java': 'before-Assist.java\n'}
        root, taku = self._fixture('before\n', texts)
        with self.assertRaisesRegex(SystemExit, 'pending'):
            apply_unowned(taku, root, False)
        self.assertEqual((root / 'external/bash/builtins/common.c').read_text(), 'before\n')
        apply_unowned(taku, root, True)
        self.assertEqual((root / 'external/bash/builtins/common.c').read_text(), 'after\n')
        apply_unowned(taku, root, False)
        permission = root / 'packages/modules/Permission'
        (permission / 'Home.java').write_text('before-Home.java\n')
        with self.assertRaisesRegex(SystemExit, 'partially applied'):
            apply_unowned(taku, root, True)


class DeviceHeadCheckTest(unittest.TestCase):
    def test_overlay_check_accepts_lane4_head(self):
        # Same shape as android_device_motorola_scout taku-on-scout @ dd22028:
        # continued overlay lines, and a comment that names worker.taku.ai.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        product = root / 'lineage_scout_taku.mk'
        prop = root / 'product.prop'
        product.write_text(
            '$(call inherit-product, vendor/taku/image/core/taku-core.mk)\n'
            'PRODUCT_PACKAGE_OVERLAYS += \\\n'
            '    packages/apps/Launcher3/scout-taku/overlay \\\n'
            '    packages/apps/Settings/scout-taku/overlay\n'
            'ro.taku.product.version=1.4.4-scout\n')
        prop.write_text(
            '# https://worker.taku.ai/... is not this feed.\n'
            'lineage.updater.uri=http://127.0.0.1:9/scout-taku-no-ota\n')
        script = r'''
set -euo pipefail
product=$1
prop=$2
grep -F 'vendor/taku/image/core/taku-core.mk' "$product" >/dev/null
grep -F 'packages/apps/Launcher3/scout-taku/overlay' "$product" >/dev/null
grep -F 'packages/apps/Settings/scout-taku/overlay' "$product" >/dev/null
grep -F 'lineage.updater.uri=http://127.0.0.1:9/scout-taku-no-ota' "$prop" >/dev/null
if grep -E '^[^#]*worker[.]taku[.]ai|^[^#]*motorola-scout/ota' "$prop" "$product" >/dev/null; then
  echo "named a public feed" >&2
  exit 1
fi
'''
        subprocess.run(['bash', '-c', script, 'check', str(product), str(prop)], check=True)


class IntegrateScriptTest(unittest.TestCase):
    def test_script_is_a_noop(self):
        script = HUB / 'tools/taku/integrate.sh'
        result = subprocess.run(['bash', str(script)], check=True, text=True,
                                stdout=subprocess.PIPE)
        self.assertIn('apply-launcher-patches.py is a no-op', result.stdout)
        self.assertIn('apply-recents-patches.py is a no-op', result.stdout)
        self.assertIn('apply-product-branding.py is a no-op', result.stdout)
        self.assertNotIn('git apply', script.read_text())


class FetchInputTest(unittest.TestCase):
    def test_public_lock_rejects_credentials_and_missing_urls(self):
        require_public({'credentialFilesIncluded': False, 'assets': [
            {'path': 'a', 'url': 'https://example.test/a'}]})
        with self.assertRaisesRegex(SystemExit, 'credential'):
            require_public({'credentialFilesIncluded': True, 'assets': []})
        with self.assertRaisesRegex(SystemExit, 'public https'):
            require_public({'assets': [{'path': 'secret', 'url': ''}]})

    def test_opt_out_makefile_drops_audio_and_ime(self):
        text = product_filters(True, True)
        self.assertIn('filter-out TakuAudioEngine', text)
        self.assertIn('filter-out TakuInputMethod', text)
        self.assertNotIn('PRODUCT_COPY_FILES', text)
        self.assertIn('SCOUT_TAKU_AUDIO=true', text)

    def test_stubs_and_makefile_are_written(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        lock = {
            'path': 'system/inputmethod/prebuilt/TakuInputMethod.apk',
            'jni': [{'path': 'system/inputmethod/jni/prebuilt/arm64-v8a/libFcitx5Core.so'}],
        }
        (root / 'system/inputmethod').mkdir(parents=True)
        (root / 'system/inputmethod/rom-input-lock.json').write_text(json.dumps(lock))
        write_audio_stubs(root)
        write_ime_stubs(root)
        write_filters(root, True, True)
        self.assertTrue((root / 'system/audio-engine/prebuilt/TakuAudioEngine.apk').is_file())
        self.assertTrue((root / 'system/audio-engine/prebuilt/Android.bp').is_file())
        self.assertIn('taku-audio-v-voices',
                      (root / 'system/audio-engine/prebuilt/Android.bp').read_text())
        self.assertTrue((root / 'system/inputmethod/jni/prebuilt/arm64-v8a/libFcitx5Core.so').is_file())
        makefile = (root / 'system/audio-engine/models/rom-files.mk').read_text()
        self.assertIn('filter-out TakuAudioEngine', makefile)
        self.assertNotIn('PRODUCT_COPY_FILES', makefile)

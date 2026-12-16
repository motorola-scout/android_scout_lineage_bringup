# SPDX-License-Identifier: Apache-2.0
"""Exercise the isolated Taku pipeline without repo sync, keys or a ROM build."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HUB = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HUB / 'tools'))
import prepare_scout_taku
from taku.fetch_inputs import isolate_fixtures, write_filters


class TakuPreflight(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.src = self.root / 'taku'
        self.release = self.root / 'release'
        self.env = dict(os.environ, SRC=str(self.src), RELEASE_SRC=str(self.release),
                        SCOUT_TAKU_MIN_FREE_GB='0', SCOUT_TAKU_AUDIO='false', SCOUT_TAKU_IME='false')

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_sync_reference_is_init_only(self):
        self.release.mkdir()
        self.env['PATH'] = str(self.root) + ':' + self.env['PATH']
        for name in ('repo', 'python3', 'git'):
            self.put(name, '#!/bin/bash\necho "$@" >> "$RELEASE_SRC/calls"\n').chmod(0o755)
        cmd = ['bash', HUB / 'tools/taku/sync.sh']
        subprocess.run(cmd, env=self.env, check=True, capture_output=True)
        calls = (self.release / 'calls').read_text().splitlines()
        self.assertIn('--reference=', next(s for s in calls if s.startswith('init ')))
        self.assertNotIn('--reference', next(s for s in calls if s.startswith('sync ')))
        self.env['SRC'] = str(self.release / 'nested')
        self.assertNotEqual(subprocess.run(cmd, env=self.env, capture_output=True).returncode, 0)
        self.assertFalse((self.release / 'nested').exists())

    def test_shallow_fork_fetches_only_missing_ancestry(self):
        origin = self.root / 'origin'
        git = lambda *args: subprocess.check_output(
            ['git', '-C', origin, *args], text=True).strip()
        origin.mkdir()
        git('init', '-q')
        for i in range(36):
            git('-c', 'user.name=Test', '-c', 'user.email=test@example.org',
                'commit', '--allow-empty', '-qm', str(i))
        repo = self.src / 'nested/fork'
        git('clone', '-q', '--depth=1', '-o', 'scout', origin.as_uri(), repo)
        pins = {'nested/fork': {'revision': git('rev-parse', 'HEAD~2'),
                                'head': git('rev-parse', 'HEAD')}}
        with patch.object(prepare_scout_taku, 'branch_pins', return_value=pins):
            prepare_scout_taku.fetch_ancestors(self.src)
            self.assertTrue((repo / '.git/shallow').exists())
            git('-C', repo, 'remote', 'remove', 'scout')
            prepare_scout_taku.fetch_ancestors(self.src)

    def test_core_filters_are_repeatable(self):
        mk = self.put('taku/system/audio-engine/models/rom-files.mk', 'PRODUCT_COPY_FILES += model\n')
        for audio in (True, False):
            for ime in (True, True, False):
                write_filters(self.src, not audio, not ime)
                self.assertEqual(mk.read_text().count('filter-out TakuInputMethod'), int(not ime))
                self.assertEqual(mk.read_text().count('PRODUCT_COPY_FILES'), int(audio))
                result = subprocess.check_output(['make', '-sf', '-'], text=True, input=f"""
SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS := scout vendor/taku/image/home/sepolicy vendor/taku/image/sepolicy
PRODUCT_PACKAGES := TakuAgent TakuAudioEngine TakuInputMethod
include {mk}
all:
\t@echo $(SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS) $(PRODUCT_PACKAGES)
""")
                expected = ['scout', 'TakuAgent']
                if audio:
                    expected.append('TakuAudioEngine')
                if ime:
                    expected.append('TakuInputMethod')
                self.assertEqual(result.split(), expected)

    def test_soong_excludes_only_nonproduct_trees(self):
        self.put('taku/tests/fixtures/lineage-updater/app/Android.bp', 'android_app {}')
        self.put('taku/system/agent-app/node_modules/example/Android.bp', '')
        isolate_fixtures(self.src)
        self.assertTrue((self.src / 'tests/.find-ignore').exists())
        self.assertTrue((self.src / 'system/agent-app/node_modules/.find-ignore').exists())
        self.assertFalse((self.src / 'system/agent-app/.find-ignore').exists())

    def test_lunch_gate_and_temporary_keys(self):
        script = self.put('tools/build_server/taku.sh', '')
        shutil.copyfile(HUB / 'tools/build_server/taku.sh', script)
        self.put('tools/taku/sync.sh', 'exit 0')
        self.put('tools/taku/fetch_inputs.py', '')
        self.put('release/vendor/lineage-priv/keys/keys.mk', '')
        self.put('release/vendor/lineage-priv/keys/releasekey.pk8', '')
        self.put('taku/vendor/lineage/vars/aosp_target_release', 'aosp_target_release=cp2a\n')
        self.put('taku/device/motorola/scout/lineage_scout_taku.mk',
                 'vendor/taku/image/core/taku-core.mk\npackages/apps/Launcher3/scout-taku/overlay\n'
                 'packages/apps/Settings/scout-taku/overlay\n')
        self.put('taku/device/motorola/scout/taku/product.prop',
                 'lineage.updater.uri=http://127.0.0.1:9/scout-taku-no-ota\n')
        self.put('taku/build/envsetup.sh', """
lunch() { [[ "$1" == lineage_scout_taku-cp2a-userdebug && -L vendor/lineage-priv ]]; }
mka() { exit 99; }
get_build_var() {
  case "$1" in
    TARGET_PRODUCT) echo lineage_scout_taku ;;
    TARGET_BUILD_VARIANT) echo userdebug ;;
    PRODUCT_NOT_DEBUGGABLE_IN_USERDEBUG) echo true ;;
    DEFAULT_SYSTEM_DEV_CERTIFICATE) echo vendor/lineage-priv/keys/releasekey ;;
    PLATFORM_SECURITY_PATCH) echo 2026-12-01 ;;
    VENDOR_SECURITY_PATCH) echo 2026-10-01 ;;
    PRODUCT_PACKAGES) echo TakuAgent TakuAssistant taku-appkit-native-tools FrameworksResScoutTaku SystemUIResScoutTaku "$EXTRA" ;;
    SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS) echo device/motorola/scout/sepolicy/taku/private ;;
    PRODUCT_SYSTEM_EXT_PROPERTIES) echo ro.scout.taku=true ro.taku.home.package=org.agentos.agent ;;
  esac
}
""")
        for extra, expected in [('', 0), ('TakuInputMethod', 1)]:
            result = subprocess.run(['bash', script, '--preflight'], env=dict(self.env, EXTRA=extra),
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            self.assertFalse((self.src / 'vendor/lineage-priv').is_symlink())

    @unittest.skipUnless(os.environ.get('SCOUT_TAKU_SOURCE'),
                         'Set SCOUT_TAKU_SOURCE to a pinned vendor/taku checkout')
    def test_real_updater_chain(self):
        from taku.apply_unowned import apply_updater_patches
        from taku.contracts import by_path
        from tools.tests import test_updater_missing_update as receiver

        taku = Path(os.environ['SCOUT_TAKU_SOURCE']).resolve()
        repo = self.src / 'packages/apps/Updater'
        repo.mkdir(parents=True)
        pin = by_path()['packages/apps/Updater']['revision']
        receiver.git(repo, 'init', '-q')
        receiver.git(repo, 'fetch', '--depth=1', os.getenv('SCOUT_UPDATER_SOURCE', receiver.REMOTE), pin)
        receiver.git(repo, 'checkout', '--detach', 'FETCH_HEAD')
        apply_updater_patches(taku, self.src, True)
        head = receiver.git(repo, 'rev-parse', 'HEAD').stdout
        apply_updater_patches(taku, self.src, False)
        apply_updater_patches(taku, self.src, True)
        self.assertEqual(receiver.git(repo, 'rev-parse', 'HEAD').stdout, head)
        case = receiver.UpdaterMissingUpdateTest()
        case.service = (repo / receiver.SERVICE).read_text()
        case.controller = (repo / receiver.CONTROLLER).read_text()
        case.status = (repo / receiver.STATUS).read_text()
        case.test_stale_status_and_valid_paths()
        with (repo / receiver.CONTROLLER).open('a') as output:
            output.write('// drift\n')
        with self.assertRaises(SystemExit):
            apply_updater_patches(taku, self.src, False)

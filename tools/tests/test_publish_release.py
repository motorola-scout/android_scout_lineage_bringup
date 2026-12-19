# SPDX-License-Identifier: Apache-2.0
"""Exercise the release publisher with local stand-ins for SSH, SCP and Git."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

PUBLISH = Path(__file__).resolve().parents[1] / 'build_server' / 'publish_release.sh'
STEPS = ['verify', 'upload', 'stage', 'generate', 'download', 'add', 'commit', 'push']
STUB = """#!/bin/bash
case "${0##*/} $*" in
    'ssh-agent '*|'ssh-add '*|'scp '*scout-build:.ssh/*) exit 0 ;;
    'ssh scout-build '*verifier*)
        step=verify
        cat > "$VERIFIER_CAPTURE"
        ;;
    'ssh -A '*)
        step=upload
        printf '%s\\n' "$*" > "$UPLOAD_CMD"
        ;;
    'scp '*scout-build:/tmp/) step=stage ;;
    'ssh scout-build '*add_release.py*) step=generate ;;
    'scp '*scout-build:/tmp/scout.json*) step=download ;;
    'git '*) step=$1 ;;
    *) exit 99 ;;
esac
echo "$step" >> "$TRACE"
if [[ $step == "$FAIL" ]]; then exit 25; fi
if [[ $step == verify ]]; then echo /staged/lineage-24.0-test-UNOFFICIAL-scout.zip; fi
"""


class PublishReleaseTest(unittest.TestCase):
    def publish(self, fail=''):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            stub = work / 'stub'
            stub.write_text(STUB)
            stub.chmod(0o755)
            for name in ('ssh', 'ssh-agent', 'ssh-add', 'scp', 'git'):
                (work / name).symlink_to(stub)
            for name in ('basename', 'dirname', 'date'):
                (work / name).symlink_to(shutil.which(name))
            log, trace = work / 'log', work / 'trace'
            capture, upload_cmd = work / 'verifier.py', work / 'upload.cmd'
            env = dict(PATH=tmp, HOME=tmp, OTA_REPO=tmp, SF_USER='test',
                       LOG=str(log), TRACE=str(trace), FAIL=fail,
                       VERIFIER_CAPTURE=str(capture), UPLOAD_CMD=str(upload_cmd))
            run = subprocess.run(['/bin/bash', str(PUBLISH)], env=env, cwd=tmp, timeout=5)
            captured = capture.read_text() if capture.exists() else ''
            upload = upload_cmd.read_text() if upload_cmd.exists() else ''
            return run.returncode, log.read_text(), trace.read_text().splitlines(), captured, upload

    def test_success(self):
        status, log, steps, captured, upload = self.publish()
        self.assertEqual(status, 0, log)
        self.assertEqual(steps, STEPS)
        self.assertIn('def verify_release_dir', captured)
        self.assertLess(upload.index('boot.img'), upload.index('lineage-24.0-test-UNOFFICIAL-scout.zip'))
        self.assertLess(upload.index('lineage-24.0-test-UNOFFICIAL-scout.zip'), upload.index('SHA256SUMS'))
        self.assertIn('feed updated', log)
        self.assertIn('DONE', log)

    def test_stops_at_first_failure(self):
        for i, step in enumerate(STEPS):
            with self.subTest(step=step):
                status, log, steps, _captured, _upload = self.publish(step)
                self.assertNotEqual(status, 0, log)
                self.assertEqual(steps, STEPS[:i + 1])
                self.assertNotIn('feed updated', log)
                self.assertNotIn('DONE', log)
                if step not in ('verify', 'upload'):
                    self.assertIn('OTA feed update failed', log)


if __name__ == '__main__':
    unittest.main()

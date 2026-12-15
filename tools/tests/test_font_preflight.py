# SPDX-License-Identifier: Apache-2.0
"""Exercise scout_font_preflight.py without a device or ROM tree."""
from pathlib import Path
import hashlib
import subprocess
from unittest.mock import patch
import sys
import tempfile
import textwrap
import unittest
import zipfile

CHECKER = Path(__file__).resolve().parents[1] / 'scout_font_preflight.py'
sys.path.insert(0, str(CHECKER.parent))
import scout_font_preflight as preflight

CERT = preflight.CERT_PATH
OVERLAY = preflight.OVERLAY_NAME


def write_tree(root, packages, entries, static='true', target='android'):
    (root / 'gapps.mk').write_text(
        'PRODUCT_PACKAGES += \\\n' + ''.join(f'    {name} \\\n' for name in packages) + '\n')
    overlay = root / 'overlay' / OVERLAY
    (overlay / 'res/values').mkdir(parents=True, exist_ok=True)
    items = '\n'.join(f'        <item>{item}</item>' for item in entries)
    (overlay / 'res/values/config.xml').write_text(textwrap.dedent(f'''\
        <?xml version="1.0" encoding="utf-8"?>
        <resources>
            <string-array name="config_fontManagerServiceCerts" translatable="false">
        {items}
            </string-array>
        </resources>
        '''))
    (overlay / 'AndroidManifest.xml').write_text(textwrap.dedent(f'''\
        <?xml version="1.0" encoding="utf-8"?>
        <manifest xmlns:android="http://schemas.android.com/apk/res/android"
            package="org.lineageos.scout.overlay.fontcert">
            <overlay android:targetPackage="{target}" android:isStatic="{static}"
                android:priority="1" />
        </manifest>
        '''))


class FontPreflightTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = Path(tmp.name) / 'device'
        self.tree.mkdir()
        write_tree(self.tree, ['gms_fsverity_cert.der', OVERLAY], [CERT])

    def errors(self, product_out=None):
        return preflight.check(self.tree, product_out)

    def test_source_trust_anchor_passes(self):
        self.assertEqual(self.errors(), [])

    def test_missing_packages_fail(self):
        (self.tree / 'gapps.mk').write_text('PRODUCT_PACKAGES += \\\n    GmsOverlay \\\n')
        errors = '\n'.join(self.errors())
        self.assertIn('gms_fsverity_cert.der', errors)
        self.assertIn(OVERLAY, errors)

    def test_empty_and_extra_anchors_fail(self):
        write_tree(self.tree, ['gms_fsverity_cert.der', OVERLAY], [])
        self.assertTrue(any('exactly' in error for error in self.errors()))
        write_tree(self.tree, ['gms_fsverity_cert.der', OVERLAY],
                   [CERT, '/system/etc/security/fsverity/other.der'])
        self.assertTrue(any('exactly' in error for error in self.errors()))

    def test_non_static_overlay_fails(self):
        write_tree(self.tree, ['gms_fsverity_cert.der', OVERLAY], [CERT], static='false')
        self.assertTrue(any('static overlay' in error for error in self.errors()))

    def test_product_out_requires_der_and_overlay(self):
        out = self.tree.parent / 'out'
        cert = out / preflight.CERT_RELATIVE
        cert.parent.mkdir(parents=True)
        cert.write_bytes(b'\x30' + b'\x00' * 200)
        apk = out / preflight.OVERLAY_APK
        apk.parent.mkdir(parents=True)
        with zipfile.ZipFile(apk, 'w') as archive:
            archive.writestr('resources.arsc', b'not the path')
        errors = '\n'.join(self.errors(out))
        self.assertIn('invalid DER', errors)
        self.assertIn('does not trust', errors)

        subprocess.run(
            ['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-keyout', '/dev/null',
             '-outform', 'DER', '-out', str(cert), '-days', '1', '-nodes', '-subj', '/CN=font'],
            check=True, capture_output=True)
        with zipfile.ZipFile(apk, 'w') as archive:
            archive.writestr('resources.arsc', CERT.encode())
        self.assertIn('Unexpected GMS', '\n'.join(self.errors(out)))
        digest = hashlib.sha256(cert.read_bytes()).hexdigest()
        with patch.object(preflight, 'CERT_SHA256', digest):
            self.assertEqual(self.errors(out), [])
            with zipfile.ZipFile(apk, 'w') as archive:
                archive.writestr('assets/unused', CERT.encode())
            self.assertTrue(self.errors(out))

    def test_cli_on_valid_tree(self):
        run = subprocess.run([sys.executable, str(CHECKER), str(self.tree)],
                             capture_output=True, text=True, timeout=5)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('passed', run.stdout)


if __name__ == '__main__':
    unittest.main()

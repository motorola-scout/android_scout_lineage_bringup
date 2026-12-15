#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that GMS font updates have exactly one fs-verity trust anchor.

FontManager enables fs-verity on a staged font, then verifies its PKCS#7
signature against config_fontManagerServiceCerts. An empty list fails closed
with "Fs-verity is not enabled" even when the certificate file is installed.
This check requires that one installed GMS certificate and rejects extra
anchors. It does not disable signature or fs-verity checks.

Usage: scout_font_preflight.py <device_tree> [--product-out DIR]
"""
import argparse
import hashlib
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ElementTree
from pathlib import Path

# MindTheGapps bfa45ac, common/proprietary/product/etc/security/fsverity.
CERT_SHA256 = '1a78f5d70b87441c7d13384179e377f4f3105be25814eef05cd95d1b736775b9'
CERT_PATH = '/product/etc/security/fsverity/gms_fsverity_cert.der'
CERT_RELATIVE = Path('product/etc/security/fsverity/gms_fsverity_cert.der')
OVERLAY_NAME = 'ScoutGmsFontCertOverlay'
CERT_PACKAGE = 'gms_fsverity_cert.der'
ARRAY_NAME = 'config_fontManagerServiceCerts'
OVERLAY_APK = Path('product/overlay/ScoutGmsFontCertOverlay.apk')


def packages(makefile):
    names = []
    continued = False
    for raw in makefile.read_text().splitlines():
        if not raw.strip():
            continued = False
            continue
        if raw.strip().startswith('#') and continued:
            continue
        line = raw.split('#', 1)[0].strip()
        if not line:
            continued = False
            continue
        if line.startswith('PRODUCT_PACKAGES'):
            continued = True
            line = line.split('+=', 1)[-1].strip()
        elif not continued:
            continue
        continued = line.endswith('\\')
        names.extend(part for part in line.replace('\\', ' ').split() if part)
    return names


def certificate_entries(config):
    root = ElementTree.parse(config).getroot()
    arrays = [node for node in root.findall('string-array')
              if node.get('name') == ARRAY_NAME]
    if len(arrays) != 1:
        raise ValueError(f'{config} must define {ARRAY_NAME} once')
    return [item.text.strip() for item in arrays[0].findall('item') if item.text]


def manifest_targets_android(manifest):
    root = ElementTree.parse(manifest).getroot()
    overlays = [node for node in root if node.tag == 'overlay' or node.tag.endswith('}overlay')]
    if len(overlays) != 1:
        return False
    overlay = overlays[0]
    static = overlay.get('{http://schemas.android.com/apk/res/android}isStatic')
    target = overlay.get('{http://schemas.android.com/apk/res/android}targetPackage')
    return target == 'android' and static == 'true'


def der_certificate(path):
    data = path.read_bytes()
    if len(data) < 128 or data[0] != 0x30:
        return False
    run = subprocess.run(
        ['openssl', 'x509', '-inform', 'DER', '-in', str(path), '-noout'],
        capture_output=True, text=True)
    return run.returncode == 0


def apk_contains_path(apk):
    with zipfile.ZipFile(apk) as archive:
        if 'resources.arsc' not in archive.namelist():
            return False
        table = archive.read('resources.arsc')
        return any(CERT_PATH.encode(enc) in table for enc in ('utf-8', 'utf-16-le'))


def check(tree, product_out=None):
    errors = []
    makefile = tree / 'gapps.mk'
    overlay = tree / 'overlay' / OVERLAY_NAME
    config = overlay / 'res/values/config.xml'
    manifest = overlay / 'AndroidManifest.xml'
    if not makefile.is_file():
        errors.append(f'Missing {makefile}')
        named = []
    else:
        named = packages(makefile)
        for name in (CERT_PACKAGE, OVERLAY_NAME):
            if name not in named:
                errors.append(f'{makefile} does not package {name}')
    if not config.is_file():
        errors.append(f'Missing {config}')
    else:
        try:
            entries = certificate_entries(config)
        except (ElementTree.ParseError, ValueError) as error:
            errors.append(str(error))
        else:
            if entries != [CERT_PATH]:
                errors.append(
                    f'{ARRAY_NAME} must be exactly [{CERT_PATH}], got {entries}')
    if not manifest.is_file() or not manifest_targets_android(manifest):
        errors.append(f'{OVERLAY_NAME} must be a static overlay of android')
    if product_out is not None:
        cert = product_out / CERT_RELATIVE
        apk = product_out / OVERLAY_APK
        if not cert.is_file() or not der_certificate(cert):
            errors.append(f'Missing or invalid DER certificate: {cert}')
        elif hashlib.sha256(cert.read_bytes()).hexdigest() != CERT_SHA256:
            errors.append(f'Unexpected GMS font signing certificate: {cert}')
        if not apk.is_file() or not apk_contains_path(apk):
            errors.append(f'Overlay does not trust {CERT_PATH}: {apk}')
    return errors


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('device_tree', type=Path)
    parser.add_argument('--product-out', type=Path)
    args = parser.parse_args(argv)
    errors = check(args.device_tree, args.product_out)
    if errors:
        for error in errors:
            print(f'FAIL {error}')
        return 1
    print('Font trust anchor checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""Check the assembled product before staging the signed Scout OTA."""
from pathlib import Path
import argparse
import filecmp
import zipfile

import scout_font_preflight


def check_emoji(vendor, out):
    for name in ('NotoColorEmoji.ttf', 'NotoColorEmojiFlags.ttf'):
        source = vendor / 'emoji' / name
        installed = out / 'system/fonts' / name
        if not installed.is_file() or not filecmp.cmp(source, installed, shallow=False):
            raise SystemExit(f'Missing or incorrect Noto 3D Emoji font: {installed}')


def check(tree, out):
    vendor = tree / 'vendor/motorola/scout'
    kernel = tree / 'device/motorola/scout-kernel'
    check_emoji(vendor, out)
    errors = scout_font_preflight.check(tree / "device/motorola/scout", out)
    if errors:
        raise SystemExit("\n".join(errors))
    required = [
        'product/apex/com.google.android.gmssystem.prodvic.apex',
        'product/priv-app/Phonesky/Phonesky.apk',
        'system_ext/priv-app/GoogleServicesFramework/GoogleServicesFramework.apk',
        'system_ext/priv-app/SetupWizard/SetupWizard.apk',
        'system_ext/priv-app/Updater/Updater.apk',
        'system_ext/priv-app/ScoutDrop/ScoutDrop.apk',
        'system_ext/etc/init/scoutdrop.rc',
        'system_ext/etc/permissions/privapp-permissions-scoutdrop.xml',
        'system_ext/etc/permissions/scoutdrop-control-permission.xml',
        'system_ext/etc/scoutdrop/radio.toml',
        'system_ext/etc/scoutdrop/drivers.toml',
        'system_ext/bin/scoutdrop',
        'product/priv-app/MotColorTone/MotColorTone.apk',
    ]
    required.extend('system_ext/bin/scoutdrop-tools/' + name
                    for name in ('owly', 'owlyd', 'iw', 'awdl_probe'))
    for name in required:
        if not (out / name).is_file() or not (out / name).stat().st_size:
            raise SystemExit(f'Missing product file: {name}')
    decoder = 'vendor/lib64/libcodec2_soft_ddpdec.so'
    for name, source in {
        'system_ext/bin/scoutdropd': vendor / 'scoutdrop/scoutdropd',
        decoder: vendor / 'proprietary' / decoder,
        'system_dlkm.img': kernel / 'system_dlkm.img',
        'vendor_dlkm.img': vendor / 'scoutdrop/vendor_dlkm.img',
    }.items():
        # Prebuilt DLKM images may receive updated AVB footers. Compare EROFS data.
        expected = source.read_bytes()
        actual = (out / name).read_bytes()
        if name.endswith('.img'):
            if expected[1024:1028] != bytes.fromhex('e2e1f5e0'):
                raise SystemExit(f'Expected raw EROFS: {source}')
            size = int.from_bytes(expected[1060:1064], 'little') << expected[1036]
            if not 0 < size <= len(expected):
                raise SystemExit(f'Invalid EROFS size: {source}')
            expected, actual = expected[:size], actual[:size]
        if actual != expected:
            raise SystemExit(f'Unexpected product contents: {name}')
    boot = (out / 'boot.img').read_bytes()
    length = int.from_bytes(boot[8:12], 'little')
    if boot[:8] != b'ANDROID!' or boot[4096:4096+length] != (kernel / 'kernel').read_bytes():
        raise SystemExit('boot.img kernel differs from pinned GKI')
    with zipfile.ZipFile(out / 'system/framework/framework.jar') as jar:
        classes = b''.join(jar.read(n) for n in jar.namelist() if n.endswith('.dex'))
        for name in (b'PixelPropsUtils', b'PixelDeviceRepository', b'PlayIntegritySpoofService',
                     b'TrickyStoreService'):
            if name not in classes:
                raise SystemExit(f'Framework missing {name.decode()}')
    print('Scout product checks passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tree', type=Path)
    parser.add_argument('product_out', type=Path)
    args = parser.parse_args()
    check(args.tree, args.product_out)

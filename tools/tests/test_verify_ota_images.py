# SPDX-License-Identifier: Apache-2.0
"""Tests for verifying staged Scout OTA zips and first-install images."""
import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_ota_images as verifier

ZIP_NAME = 'lineage-24.0-20261213-UNOFFICIAL-scout.zip'


def _varint(value):
    out = bytearray()
    while True:
        byte = value & 0x7f
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _field_varint(number, value):
    return _varint((number << 3) | 0) + _varint(value)


def _field_bytes(number, data):
    return _varint((number << 3) | 2) + _varint(len(data)) + data


def _build_manifest(partitions, extra_fields=b''):
    chunks = [_field_varint(3, 4096), extra_fields]
    for name, info in partitions:
        update = _field_bytes(1, name.encode('utf-8'))
        # Include dummy extra fields to exercise skipping (fixed32, fixed64, bytes).
        update += _varint((2 << 3) | 0) + _varint(0)
        update += _field_bytes(8, b'\x00' * 4)
        if info is not None:
            size, digest = info
            pi = b''
            if size is not None:
                pi += _field_varint(1, size)
            if digest is not None:
                pi += _field_bytes(2, digest)
            update += _field_bytes(7, pi)
        chunks.append(_field_bytes(13, update))
    return b''.join(chunks)


def _build_payload(manifest, magic=b'CrAU', version=2, manifest_size=None, sig_size=0, trailing=b''):
    if manifest_size is None:
        manifest_size = len(manifest)
    header = struct.pack('>4sQQL', magic, version, manifest_size, sig_size)
    return header + manifest + (b'\x00' * sig_size) + trailing


def _sha256(data):
    return hashlib.sha256(data).digest()


def _write_sums(release_dir, files, binary_marker=False):
    marker = '*' if binary_marker else ' '
    lines = []
    for name in files:
        digest = hashlib.sha256((release_dir / name).read_bytes()).hexdigest()
        lines.append(f'{digest} {marker}{name}')
    (release_dir / 'SHA256SUMS').write_text('\n'.join(lines) + '\n', encoding='utf-8')


class VerifyOtaImagesTest(unittest.TestCase):
    def _stage(self, root, *, payload=None, extra_images=(), omit_from_sums=(),
               override_payload=None, binary_marker=False):
        images = {}
        payload_parts = []
        for part in verifier.REQUIRED_PARTITIONS:
            data = f'{part}-image-bytes'.encode('utf-8') * 32
            images[f'{part}.img'] = data
            (root / f'{part}.img').write_bytes(data)
            info = (len(data), _sha256(data))
            if override_payload and part in override_payload:
                info = override_payload[part]
            payload_parts.append((part, info))
        # Extra partition in payload (e.g. system) should be ignored safely.
        payload_parts.append(('system', (8192, _sha256(b'system'))))
        for name in extra_images:
            (root / name).write_bytes(b'extra-image-bytes')
        if payload is None:
            extra_fields = (_varint((15 << 3) | 1) + b'\x01' * 8 +
                            _varint((16 << 3) | 5) + b'\x02' * 4)
            manifest = _build_manifest(payload_parts, extra_fields=extra_fields)
            payload = _build_payload(manifest, sig_size=4, trailing=b'blobdata')
        zip_path = root / ZIP_NAME
        with zipfile.ZipFile(zip_path, 'w') as archive:
            archive.writestr('META-INF/com/android/metadata', 'post-build=test:user/release-keys\n')
            if payload is not False:
                archive.writestr('payload.bin', payload)
        all_files = [ZIP_NAME, *(f'{p}.img' for p in verifier.REQUIRED_PARTITIONS), *extra_images]
        listed = [name for name in all_files if name not in omit_from_sums]
        _write_sums(root, listed, binary_marker=binary_marker)
        return zip_path

    def test_valid_release_passes_with_extra_image_and_binary_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            expected = self._stage(root, extra_images=('vendor_dlkm.img',), binary_marker=True)
            self.assertEqual(verifier.verify_release_dir(root), expected)
            self.assertEqual(verifier.main([str(root)]), 0)

    def test_missing_required_image_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._stage(root)
            (root / 'init_boot.img').unlink()
            with self.assertRaisesRegex(verifier.VerificationError, 'Missing first-install image: init_boot.img'):
                verifier.verify_release_dir(root)

    def test_image_omitted_from_sha256sums_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._stage(root, omit_from_sums=('vbmeta.img',))
            with self.assertRaisesRegex(verifier.VerificationError, 'missing required entries: vbmeta.img'):
                verifier.verify_release_dir(root)

    def test_zip_omitted_from_sha256sums_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._stage(root, omit_from_sums=(ZIP_NAME,))
            with self.assertRaisesRegex(verifier.VerificationError, f'missing required entries: {ZIP_NAME}'):
                verifier.verify_release_dir(root)

    def test_sha256sums_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._stage(root)
            (root / 'boot.img').write_bytes(b'corrupted-boot')
            with self.assertRaisesRegex(verifier.VerificationError, 'boot.img: SHA-256 .* differs from SHA256SUMS'):
                verifier.verify_release_dir(root)

    def test_payload_hash_mismatch_fails_even_when_sha256sums_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            other_size = len(b'init_boot-image-bytes' * 32)
            self._stage(root, override_payload={'init_boot': (other_size, _sha256(b'different'))})
            with self.assertRaisesRegex(verifier.VerificationError, 'init_boot.img: SHA-256 .* differs from payload.bin'):
                verifier.verify_release_dir(root)

    def test_payload_size_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._stage(root, override_payload={'dtbo': (4096, _sha256(b'dtbo'))})
            with self.assertRaisesRegex(verifier.VerificationError, 'dtbo.img: size .* differs from payload.bin 4096'):
                verifier.verify_release_dir(root)

    def test_missing_or_corrupt_payload_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._stage(root, payload=False)
            with self.assertRaisesRegex(verifier.VerificationError, 'missing payload.bin'):
                verifier.verify_release_dir(root)
        cases = [
            ('invalid magic', _build_payload(b'\x00', magic=b'NOPE')),
            ('unsupported payload.bin version', _build_payload(b'\x00', version=1)),
            ('truncated', b'CrAU'),
            ('exceeds file size', _build_payload(b'\x00' * 4, manifest_size=1024)),
            ('Truncated length-delimited field', _build_payload(b'\x0a\x20abc')),
        ]
        for message, payload in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self._stage(root, payload=payload)
                with self.assertRaisesRegex(verifier.VerificationError, message):
                    verifier.verify_release_dir(root)

    def test_duplicate_and_incomplete_partitions_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dup = _build_manifest([
                ('boot', (10, b'\x00' * 32)),
                ('boot', (10, b'\x00' * 32)),
            ])
            self._stage(root, payload=_build_payload(dup))
            with self.assertRaisesRegex(verifier.VerificationError, 'Duplicate partition entry.*boot'):
                verifier.verify_release_dir(root)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            incomplete = _build_manifest([
                ('boot', (10, b'\x00' * 31)),
                *[(p, (10, b'\x00' * 32)) for p in verifier.REQUIRED_PARTITIONS[1:]],
            ])
            self._stage(root, payload=_build_payload(incomplete))
            with self.assertRaisesRegex(verifier.VerificationError, 'incomplete new_partition_info for boot'):
                verifier.verify_release_dir(root)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._stage(root)
            missing = _build_manifest([
                (p, (len((root / f'{p}.img').read_bytes()), _sha256((root / f'{p}.img').read_bytes())))
                for p in verifier.REQUIRED_PARTITIONS if p != 'vbmeta'
            ])
            self._stage(root, payload=_build_payload(missing))
            with self.assertRaisesRegex(verifier.VerificationError, 'missing partition vbmeta'):
                verifier.verify_release_dir(root)

    def test_malformed_and_traversal_sha256sums_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._stage(root)
            sums = root / 'SHA256SUMS'
            original = sums.read_text(encoding='utf-8')
            sums.write_text(original + f'{"a" * 64}  ../escape.img\n', encoding='utf-8')
            with self.assertRaisesRegex(verifier.VerificationError, 'Invalid filename'):
                verifier.verify_release_dir(root)
            sums.write_text(original + original.splitlines()[0] + '\n', encoding='utf-8')
            with self.assertRaisesRegex(verifier.VerificationError, 'Duplicate entry'):
                verifier.verify_release_dir(root)
            sums.write_text('not-a-checksum-line\n', encoding='utf-8')
            with self.assertRaisesRegex(verifier.VerificationError, 'Malformed SHA256SUMS'):
                verifier.verify_release_dir(root)

    def test_multiple_zips_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._stage(root)
            (root / 'lineage-24.0-20261214-UNOFFICIAL-scout.zip').write_bytes(b'second')
            with self.assertRaisesRegex(verifier.VerificationError, 'found 2'):
                verifier.verify_release_dir(root)


if __name__ == '__main__':
    unittest.main()

#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify staged Scout OTA releases and first-install images against payload.bin.

Checks that the release directory holds exactly one Scout OTA zip, SHA256SUMS,
and all five first-install images (boot, init_boot, vendor_boot, dtbo, vbmeta);
that SHA256SUMS covers those six files and every listed file matches its digest
in a single streaming pass; and that each standalone image matches the size and
SHA-256 recorded in payload.bin's DeltaArchiveManifest.
"""
import argparse
import hashlib
from pathlib import Path
import re
import stat
import struct
import sys
import zipfile

ZIP_GLOB = 'lineage-24.0-*-UNOFFICIAL-scout.zip'
REQUIRED_PARTITIONS = ('boot', 'init_boot', 'vendor_boot', 'dtbo', 'vbmeta')
PAYLOAD_MAGIC = b'CrAU'
PAYLOAD_VERSION = 2
HEADER_STRUCT = struct.Struct('>4sQQL')
MAX_MANIFEST_SIZE = 64 * 1024 * 1024
SUM_LINE_RE = re.compile(r'^([0-9a-fA-F]{64}) [ *](.+)$')
CHUNK_SIZE = 1024 * 1024


class VerificationError(Exception):
    """Raised when a staged release fails integrity or payload verification."""


def _read_varint(buf, pos, end):
    value = 0
    shift = 0
    while True:
        if pos >= end:
            raise VerificationError('Truncated protobuf varint in payload manifest')
        byte = buf[pos]
        pos += 1
        if shift == 63 and byte > 1:
            raise VerificationError('Overflowing protobuf varint in payload manifest')
        value |= (byte & 0x7f) << shift
        if not (byte & 0x80):
            return value, pos
        shift += 7
        if shift > 63:
            raise VerificationError('Overflowing protobuf varint in payload manifest')


def _iter_fields(buf):
    pos = 0
    end = len(buf)
    while pos < end:
        tag, pos = _read_varint(buf, pos, end)
        field_number = tag >> 3
        wire_type = tag & 0x07
        if field_number == 0:
            raise VerificationError('Invalid protobuf field number 0 in payload manifest')
        if wire_type == 0:
            value, pos = _read_varint(buf, pos, end)
        elif wire_type == 1:
            if pos + 8 > end:
                raise VerificationError('Truncated 64-bit field in payload manifest')
            value = buf[pos:pos + 8]
            pos += 8
        elif wire_type == 2:
            length, pos = _read_varint(buf, pos, end)
            if length > end - pos:
                raise VerificationError('Truncated length-delimited field in payload manifest')
            value = buf[pos:pos + length]
            pos += length
        elif wire_type == 5:
            if pos + 4 > end:
                raise VerificationError('Truncated 32-bit field in payload manifest')
            value = buf[pos:pos + 4]
            pos += 4
        else:
            raise VerificationError(f'Unsupported protobuf wire type {wire_type} in payload manifest')
        yield field_number, wire_type, value


def _parse_partition_info(raw):
    size = None
    digest = None
    for field_number, wire_type, value in _iter_fields(raw):
        if field_number == 1:
            if wire_type != 0:
                raise VerificationError('Invalid wire type for PartitionInfo.size')
            if size is not None:
                raise VerificationError('Duplicate PartitionInfo.size in payload manifest')
            size = value
        elif field_number == 2:
            if wire_type != 2:
                raise VerificationError('Invalid wire type for PartitionInfo.hash')
            if digest is not None:
                raise VerificationError('Duplicate PartitionInfo.hash in payload manifest')
            digest = bytes(value)
    return size, digest


def _parse_partition_update(raw):
    name = None
    info = None
    for field_number, wire_type, value in _iter_fields(raw):
        if field_number == 1:
            if wire_type != 2:
                raise VerificationError('Invalid wire type for PartitionUpdate.partition_name')
            if name is not None:
                raise VerificationError('Duplicate PartitionUpdate.partition_name in payload manifest')
            try:
                name = bytes(value).decode('utf-8')
            except UnicodeDecodeError as error:
                raise VerificationError('Non-UTF-8 partition name in payload manifest') from error
        elif field_number == 7:
            if wire_type != 2:
                raise VerificationError('Invalid wire type for PartitionUpdate.new_partition_info')
            if info is not None:
                raise VerificationError('Duplicate PartitionUpdate.new_partition_info in payload manifest')
            info = _parse_partition_info(value)
    if not name:
        raise VerificationError('PartitionUpdate entry is missing partition_name')
    return name, info


def _parse_manifest_partitions(manifest):
    partitions = {}
    for field_number, wire_type, value in _iter_fields(manifest):
        if field_number != 13:
            continue
        if wire_type != 2:
            raise VerificationError('Invalid wire type for DeltaArchiveManifest.partitions')
        name, info = _parse_partition_update(value)
        if name in partitions:
            raise VerificationError(f'Duplicate partition entry in payload manifest: {name}')
        partitions[name] = info
    return partitions


def _read_exact(stream, count, label):
    chunks = []
    remaining = count
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            raise VerificationError(f'Truncated {label} in payload.bin')
        chunks.append(chunk)
        remaining -= len(chunk)
    return b''.join(chunks)


def read_payload_partitions(zip_path):
    """Return {partition_name: (size, sha256_bytes)} from an OTA zip's payload.bin."""
    try:
        archive = zipfile.ZipFile(zip_path, 'r')
    except (OSError, zipfile.BadZipFile) as error:
        raise VerificationError(f'Invalid OTA zip {zip_path.name}: {error}') from error
    with archive:
        try:
            entry = archive.getinfo('payload.bin')
        except KeyError as error:
            raise VerificationError(f'{zip_path.name}: missing payload.bin') from error
        if entry.file_size < HEADER_STRUCT.size:
            raise VerificationError(f'{zip_path.name}: payload.bin header is truncated')
        with archive.open(entry, 'r') as stream:
            header = _read_exact(stream, HEADER_STRUCT.size, 'header')
            magic, version, manifest_size, signature_size = HEADER_STRUCT.unpack(header)
            if magic != PAYLOAD_MAGIC:
                raise VerificationError(f'{zip_path.name}: payload.bin has invalid magic {magic!r}')
            if version != PAYLOAD_VERSION:
                raise VerificationError(
                    f'{zip_path.name}: unsupported payload.bin version {version} (expected {PAYLOAD_VERSION})')
            if manifest_size == 0 or manifest_size > MAX_MANIFEST_SIZE:
                raise VerificationError(
                    f'{zip_path.name}: invalid payload.bin manifest size {manifest_size}')
            if HEADER_STRUCT.size + manifest_size + signature_size > entry.file_size:
                raise VerificationError(f'{zip_path.name}: payload.bin manifest exceeds file size')
            manifest = _read_exact(stream, manifest_size, 'manifest')
    return _parse_manifest_partitions(manifest)


def _require_regular_file(path, label):
    try:
        info = path.lstat()
    except OSError as error:
        raise VerificationError(f'Missing {label}: {path.name}') from error
    if not stat.S_ISREG(info.st_mode):
        raise VerificationError(f'Expected regular file for {label}: {path.name}')
    if info.st_size == 0:
        raise VerificationError(f'Empty {label}: {path.name}')
    return info.st_size


def _parse_sha256sums(path):
    _require_regular_file(path, 'SHA256SUMS')
    try:
        text = path.read_bytes().decode('utf-8')
    except UnicodeDecodeError as error:
        raise VerificationError('SHA256SUMS is not valid UTF-8') from error
    entries = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        match = SUM_LINE_RE.fullmatch(line)
        if not match:
            raise VerificationError(f'Malformed SHA256SUMS line {lineno}: {line!r}')
        digest_hex, name = match.group(1).lower(), match.group(2)
        if (not name or name in ('.', '..') or '/' in name or '\\' in name or '\x00' in name):
            raise VerificationError(f'Invalid filename in SHA256SUMS line {lineno}: {name!r}')
        if name in entries:
            raise VerificationError(f'Duplicate entry in SHA256SUMS: {name}')
        entries[name] = digest_hex
    if not entries:
        raise VerificationError('SHA256SUMS contains no entries')
    return entries


def _hash_file(path):
    digest = hashlib.sha256()
    size = 0
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b''):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.digest()


def verify_release_dir(release_dir):
    """Verify a staged release directory and return the verified OTA zip Path."""
    release_dir = Path(release_dir)
    if not release_dir.is_dir():
        raise VerificationError(f'Release directory does not exist: {release_dir}')
    zips = sorted(release_dir.glob(ZIP_GLOB))
    if len(zips) != 1:
        raise VerificationError(
            f'Expected exactly one {ZIP_GLOB} in {release_dir}, found {len(zips)}')
    zip_path = zips[0]
    _require_regular_file(zip_path, 'OTA zip')

    required_images = tuple(f'{part}.img' for part in REQUIRED_PARTITIONS)
    for image_name in required_images:
        _require_regular_file(release_dir / image_name, 'first-install image')

    sums = _parse_sha256sums(release_dir / 'SHA256SUMS')
    missing_from_sums = [name for name in (zip_path.name, *required_images) if name not in sums]
    if missing_from_sums:
        raise VerificationError(
            'SHA256SUMS is missing required entries: ' + ', '.join(missing_from_sums))

    verified = {}
    for name, expected_hex in sums.items():
        file_path = release_dir / name
        _require_regular_file(file_path, 'checksummed file')
        actual_size, actual_digest = _hash_file(file_path)
        if actual_digest.hex() != expected_hex:
            raise VerificationError(
                f'{name}: SHA-256 {actual_digest.hex()} differs from SHA256SUMS {expected_hex}')
        verified[name] = (actual_size, actual_digest)

    partitions = read_payload_partitions(zip_path)
    for part in REQUIRED_PARTITIONS:
        image_name = f'{part}.img'
        if part not in partitions:
            raise VerificationError(f'{zip_path.name}: payload.bin is missing partition {part}')
        info = partitions[part]
        if info is None or info[0] is None or info[0] == 0 or info[1] is None or len(info[1]) != 32:
            raise VerificationError(
                f'{zip_path.name}: payload.bin has incomplete new_partition_info for {part}')
        expected_size, expected_digest = info
        actual_size, actual_digest = verified[image_name]
        if actual_size != expected_size:
            raise VerificationError(
                f'{image_name}: size {actual_size} differs from payload.bin {expected_size}')
        if actual_digest != expected_digest:
            raise VerificationError(
                f'{image_name}: SHA-256 {actual_digest.hex()} differs from payload.bin '
                f'{expected_digest.hex()}')
    return zip_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release_dir', type=Path, help='Directory with OTA zip, images, and SHA256SUMS')
    args = parser.parse_args(argv)
    try:
        zip_path = verify_release_dir(args.release_dir)
    except VerificationError as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 1
    print(f'Verified {zip_path.name} and {len(REQUIRED_PARTITIONS)} first-install images against payload.bin')
    return 0


if __name__ == '__main__':
    sys.exit(main())

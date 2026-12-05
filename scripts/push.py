#!/usr/bin/env python3
"""Build the native macOS helper that seals notifications for the relay."""
from pathlib import Path
import argparse
import hashlib
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def compile_swift(sources, binary, receipt):
    """Compile the Swift sources into binary, unless the receipt holds the fingerprint of the same sources.

    Return True when it compiled a new binary.
    """
    fingerprint = hashlib.sha256(b''.join(source.read_bytes() for source in sources)).hexdigest()
    if binary.is_file() and receipt.is_file() and receipt.read_text() == fingerprint:
        return False
    with tempfile.TemporaryDirectory(dir=binary.parent) as temp:
        output = Path(temp) / binary.name
        subprocess.run(['xcrun', 'swiftc', '-parse-as-library', '-O', *map(str, sources), '-o', str(output)], check=True)
        output.chmod(0o700)
        os.replace(output, binary)
    receipt.write_text(fingerprint)
    receipt.chmod(0o600)
    return True


def build_encryption(directory):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if directory.is_symlink():
        raise SystemExit('The push directory must not be a symbolic link.')
    compile_swift([ROOT / 'scripts/push-envelope.swift', ROOT / 'scripts/push-encrypt.swift'],
                  directory / 'push-encrypt', directory / 'encryption.sha256')
    subprocess.run([str(directory / 'push-encrypt'), str(directory), 'setup'], check=True, stdout=subprocess.DEVNULL)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=ROOT / '.runtime/host')
    parser.add_argument('--rebuild', action='store_true', required=True)
    args = parser.parse_args()
    build_encryption(args.data_dir.resolve() / 'push')


if __name__ == '__main__':
    main()

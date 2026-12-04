"""Verify workflow secret parts against the approved reference checksums."""
import argparse
import json
import os
from pathlib import Path

from scripts.prepare_reference import CHUNK_COUNT, restore
from scripts.resolve import Reference, digest


class PreflightError(ValueError):
    pass


def verify_reference(parts, expected):
    checksums = expected['parts']
    if not 1 <= len(checksums) <= CHUNK_COUNT:
        raise PreflightError('Invalid number of reference checksums.')
    for index, checksum in enumerate(checksums, 1):
        part = parts[index - 1] if index <= len(parts) else ''
        if not part:
            raise PreflightError(f'TTGT_REFERENCE_{index} is missing.')
        if digest(part.encode()) != checksum:
            raise PreflightError(f'TTGT_REFERENCE_{index} does not match its SHA-256.')
    if any(parts[len(checksums):]):
        raise PreflightError('Unexpected extra reference secret parts.')
    payload = restore(parts)
    if digest(payload) != expected['payloadSha256']:
        raise PreflightError('Restored reference does not match the approved SHA-256.')
    if Reference(json.loads(payload)).version != expected['baseVersion']:
        raise PreflightError('Restored reference does not match the approved base version.')
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checksums', type=Path)
    parser.add_argument('target', type=Path)
    args = parser.parse_args()
    expected = json.loads(args.checksums.read_bytes())
    parts = [os.environ.get(f'TTGT_REFERENCE_{i}', '') for i in range(1, CHUNK_COUNT + 1)]
    try:
        payload = verify_reference(parts, expected)
    except PreflightError as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit('Unable to decode or validate the private reference.') from None
    args.target.write_bytes(payload)
    print(f"Reference preflight passed: {len(expected['parts'])} parts and base version verified.")


if __name__ == '__main__':
    main()

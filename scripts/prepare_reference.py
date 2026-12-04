"""Export the private, versioned reference from the Android seed."""
import argparse
import base64
import gzip
import json
from pathlib import Path

from scripts.resolve import REFERENCE_FIELDS, Reference, base_version, data_bytes

CHUNK_SIZE = 45_000
CHUNK_COUNT = 5


def prepare(seed, aliases):
    if seed['formatVersion'] != 1:
        raise ValueError('Unsupported Android snapshot')
    value = {field: seed[field] for field in REFERENCE_FIELDS}
    value['baseVersion'] = base_version(value)
    value['aliases'] = aliases
    Reference(value)
    return value


def chunks(content):
    encoded = base64.b64encode(gzip.compress(content, mtime=0)).decode()
    pieces = [encoded[i:i+CHUNK_SIZE] for i in range(0, len(encoded), CHUNK_SIZE)]
    if len(pieces) > CHUNK_COUNT:
        raise ValueError(f'Эталону нужно больше {CHUNK_COUNT} секретов')
    return pieces


def restore(secrets):
    return gzip.decompress(base64.b64decode(''.join(secrets), validate=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('seed', type=Path)
    parser.add_argument('aliases', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--secret-dir', type=Path)
    args = parser.parse_args()
    value = prepare(json.loads(args.seed.read_bytes()), json.loads(args.aliases.read_bytes()))
    data = data_bytes(value)
    args.output.write_bytes(data)
    if args.secret_dir:
        args.secret_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        for i, part in enumerate(chunks(data), 1):
            path = args.secret_dir / f'TTGT_REFERENCE_{i}'
            if path.exists():
                raise FileExistsError(path)
            with path.open('x') as out:
                path.chmod(0o600)
                out.write(part)
    print(value['baseVersion'])


if __name__ == '__main__':
    main()

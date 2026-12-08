"""Explicit publication/withdrawal of the approved 0.4 baseline snapshot.

Only the single proven baseline may be activated in 0.5. Future snapshots
need a new approval policy and version-scoped replacement references.
"""
import argparse
import json
from pathlib import Path
import tempfile

from scripts.resolve import data_bytes, digest
from scripts.semester_pdf import require
from scripts.semester_snapshot import manifest_for, project, stage, verify
from scripts.semester_identity import load_seed
from scripts.verify_semester_fixture import BASE_VERSION

DIRECTORY = 'semester-snapshots'
INDEX = 'index.json'
APPROVED_SHA = 'd2b217ea861ad6fc8adc107e76fa2cda556a252720f16cbdc4f3096333210ec3'


def pointer(manifest):
    meta = manifest['snapshot']
    sha = meta['sha256']
    require(sha == APPROVED_SHA and manifest['baseVersion'] == BASE_VERSION,
            'snapshot is not approved for publication')
    return {
        'baseVersion': manifest['baseVersion'],
        'academicYear': manifest['academicYear'], 'semester': manifest['semester'],
        'sha256': sha, 'bytes': meta['bytes'],
        'path': f'{DIRECTORY}/{sha}/{meta["file"]}',
        'manifestPath': f'{DIRECTORY}/{sha}/manifest.json',
        'coverage': manifest['coverage'],
    }


def empty_index():
    return {'formatVersion': 1, 'kind': 'ttgt-semester-index', 'active': None, 'available': []}


def canonical_read(path):
    require(path.is_file() and not path.is_symlink(), 'invalid index file')
    content = path.read_bytes()
    value = json.loads(content)
    require(content == data_bytes(value), 'noncanonical index')
    return value


def validate_registry(root, replacement_base):
    """Check all stored packages and the active pointer; no writes."""
    if not root.exists() and not root.is_symlink():
        return empty_index()
    require(root.is_dir() and not root.is_symlink(), 'invalid semester registry')
    value = canonical_read(root / INDEX)
    require(isinstance(value, dict) and set(value) == set(empty_index())
            and type(value['formatVersion']) is int and value['formatVersion'] == 1
            and value['kind'] == 'ttgt-semester-index' and isinstance(value['available'], list),
            'invalid semester index schema')
    expected = []
    packages = sorted(p for p in root.iterdir() if p.name != INDEX)
    for package in packages:
        require(package.name == APPROVED_SHA and package.is_dir() and not package.is_symlink(),
                'unapproved registry entry')
        expected.append(pointer(verify(package)))
    require(value['available'] == expected, 'registry inventory mismatch')
    active = value['active']
    if active is not None:
        require(active in expected, 'active snapshot is missing or inconsistent')
        require(active['baseVersion'] == replacement_base == BASE_VERSION,
                'active snapshot incompatible with replacement base')
    return value


def write_index(root, value):
    """Commit a complete pointer by an atomic same-directory rename."""
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data_bytes(value))
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(root / INDEX)
    finally:
        temp.unlink(missing_ok=True)


def publish(root, seed, replacement_base):
    # Reject incompatible activation before creating or mutating any files.
    require(replacement_base == BASE_VERSION, 'replacement base is not approved')
    payload = project(seed)
    manifest = manifest_for(payload)
    entry = pointer(manifest)
    current = validate_registry(root, replacement_base)
    new = {'formatVersion': 1, 'kind': 'ttgt-semester-index', 'active': entry,
           'available': [entry]}
    if current == new:
        return {'result': 'unchanged', **new}
    require(root.parent.is_dir(), 'missing public directory')
    if not root.exists():
        # First publication is prepared as a complete sibling directory.
        with tempfile.TemporaryDirectory(prefix='.semester-registry-', dir=root.parent) as tmp:
            candidate = Path(tmp) / 'registry'
            candidate.mkdir()
            stage(candidate / APPROVED_SHA, manifest, payload)
            write_index(candidate, new)
            validate_registry(candidate, replacement_base)
            require(not root.exists(), 'semester registry already exists')
            candidate.rename(root)
    else:
        # Only the approved existing immutable package can be reactivated.
        require(current['available'] == [entry], 'approved package missing')
        write_index(root, new)
    validate_registry(root, replacement_base)
    return {'result': 'activated', **new}


def rollback(root, replacement_base):
    """Withdraw active server pointer, keep immutable package for reactivation.

    0.5 has only one approved base. The previous working state is the bundled
    Android baseline. Do not select any other base or modify replacements.
    """
    current = validate_registry(root, replacement_base)
    if current['active'] is None:
        return {'result': 'unchanged', **current}
    new = dict(current, active=None)
    write_index(root, new)
    validate_registry(root, replacement_base)
    return {'result': 'withdrawn', **new}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('publish', 'rollback', 'verify'))
    parser.add_argument('--public', type=Path, required=True)
    parser.add_argument('--apk', type=Path)
    args = parser.parse_args()
    require(args.public.is_dir() and not args.public.is_symlink(), 'invalid public directory')
    # Import lazily to avoid an update.py -> registry -> update.py cycle.
    from scripts.update import validate_public
    validate_public(args.public)
    replacement_base = canonical_read(args.public / 'manifest.json')['baseVersion']
    root = args.public / DIRECTORY
    if args.mode == 'publish':
        require(args.apk is not None, 'pinned APK is required')
        result = publish(root, load_seed(args.apk), replacement_base)
    elif args.mode == 'rollback':
        require(args.apk is None, 'rollback does not use APK')
        result = rollback(root, replacement_base)
    else:
        result = validate_registry(root, replacement_base)
    validate_public(args.public)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

"""Build or validate an independent TTGT Android release manifest."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess

PACKAGE = 'ru.ttgt.schedule'
CERT = '00c4eb53164be59f8eb74b0099b1250d4e8c35f5bac6fffe9393f13247edd938'
REPO = 'https://github.com/kaspe81/ttgt-schedule-releases'
VERSION = r'[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}(?:-rc\.[1-9][0-9]{0,3})?'
DRIVE_ID = r'[A-Za-z0-9_-]{10,100}'
DRIVE = rf'https://drive\.google\.com/(?:file/d/{DRIVE_ID}/view(?:\?usp=(?:sharing|drivesdk))?|uc\?(?:export=download&id={DRIVE_ID}|id={DRIVE_ID}&export=download))'
DATE = r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z'
LIMIT = 32768


def apk_url(version):
    return f'{REPO}/releases/download/v{version}/TTGT-Schedule-v{version}.apk'


def bounded(value, low, high):
    return type(value) is int and low <= value <= high


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def validate_entry(entry):
    if not isinstance(entry, dict):
        raise ValueError('Invalid release entry')
    version = entry.get('version')
    channel = entry.get('channel')
    notes = entry.get('changelog')
    published = entry.get('publishedAt')
    fallback = entry.get('fallbackDownloadUrl')
    if not matches(VERSION, version) or channel != ('rc' if '-rc.' in version else 'stable'):
        raise ValueError('Invalid release version or channel')
    if (
        entry.get('packageName') != PACKAGE
        or not bounded(entry.get('build'), 1, 2100000000)
        or not bounded(entry.get('minSdk'), 1, 200)
        or not bounded(entry.get('sizeBytes'), 1, 512 * 1024 * 1024)
        or not matches(r'[a-f0-9]{64}', entry.get('sha256'))
        or entry.get('downloadUrl') != apk_url(version)
        or (fallback is not None and not matches(DRIVE, fallback))
        or not matches(DATE, published)
        or not isinstance(notes, list) or not 1 <= len(notes) <= 20
        or any(not isinstance(note, str) or not note.strip()
               or len(note.encode('utf-16-le')) > 600
               or re.search(r'[\x00-\x1f\x7f]', note) for note in notes)
    ):
        raise ValueError('Invalid release metadata')
    datetime.fromisoformat(published.replace('Z', '+00:00'))
    return entry


def validate(path):
    with path.open('rb') as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError('Update manifest exceeds 32 KiB')
    root = json.loads(raw)
    if not isinstance(root, dict) or not bounded(root.get('formatVersion'), 1, 1):
        raise ValueError('Unknown update manifest format')
    validate_entry(root)
    if root.get('otherChannel') is not None:
        other = validate_entry(root['otherChannel'])
        if 'otherChannel' in other or root['channel'] == other['channel'] or root['build'] == other['build']:
            raise ValueError('Duplicate or nested update channel')
    return root


def generate(args):
    with args.apk.open('rb') as stream:
        sha256 = hashlib.file_digest(stream, 'sha256').hexdigest()
    badging = subprocess.check_output([args.aapt2, 'dump', 'badging', str(args.apk)], text=True)
    identity = re.search(r"^package: name='([^']+)' versionCode='([0-9]+)' versionName='([^']+)'", badging, re.M)
    sdk = re.search(r"^minSdkVersion:'([0-9]+)'", badging, re.M)
    signature = subprocess.check_output(
        [args.apksigner, 'verify', '--print-certs', str(args.apk)], text=True)
    certs = re.findall(r'certificate SHA-256 digest: ([0-9a-f]{64})', signature)
    if identity is None or sdk is None or certs != [CERT]:
        raise ValueError('APK metadata or TTGT signing certificate is invalid')
    package, build, version = identity.groups()
    if args.apk.name != f'TTGT-Schedule-v{version}.apk' or int(sdk[1]) != 24:
        raise ValueError('Unexpected APK name or minSdk')
    entry = {
        'formatVersion': 1, 'version': version, 'build': int(build), 'packageName': package,
        'channel': 'rc' if '-rc.' in version else 'stable', 'publishedAt': args.published_at,
        'downloadUrl': apk_url(version), 'sizeBytes': args.apk.stat().st_size,
        'sha256': sha256, 'minSdk': int(sdk[1]), 'changelog': args.change,
    }
    if args.fallback:
        entry['fallbackDownloadUrl'] = args.fallback
    validate_entry(entry)
    if args.previous:
        previous = validate(args.previous)
        releases = [previous] + ([previous['otherChannel']] if previous.get('otherChannel') else [])
        if any(release['build'] >= entry['build'] for release in releases):
            raise ValueError('The next build must be greater than every published build')
        other = next((release for release in releases if release['channel'] != entry['channel']), None)
        if other:
            entry['otherChannel'] = {k: v for k, v in other.items() if k not in ('formatVersion', 'otherChannel')}
    with args.output.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(entry, ensure_ascii=False, indent=2) + '\n')
    validate(args.output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    check = sub.add_parser('validate')
    check.add_argument('path', type=Path)
    create = sub.add_parser('generate')
    create.add_argument('apk', type=Path)
    create.add_argument('--published-at', required=True)
    create.add_argument('--fallback')
    create.add_argument('--previous', type=Path)
    create.add_argument('--change', required=True, action='append')
    create.add_argument('--output', type=Path, required=True)
    create.add_argument('--aapt2', default='aapt2')
    create.add_argument('--apksigner', default='apksigner')
    args = parser.parse_args()
    if args.command == 'validate':
        validate(args.path)
    else:
        generate(args)


if __name__ == '__main__':
    main()

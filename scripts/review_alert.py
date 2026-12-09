"""Report unresolved public-sheet rows once per PDF revision (no reference dump)."""
import argparse
import json
from pathlib import Path
import re
import subprocess

REPO = 'kaspe81/ttgt-schedule-data'
BOT = 'github-actions[bot]'


def safe(value, limit=250):
    # Plain fenced/indented display, no user mentions or HTML.
    return ' '.join(str(value).split())[:limit].replace('@', '＠').replace('<', '‹').replace('>', '›')


def issue_for(report):
    if report.get('processingStatus') not in ('incomplete', 'invalid'):
        return None
    sha = report.get('documentSha256')
    issues = report.get('issues', [])
    if not isinstance(sha, str) or not re.fullmatch('[a-f0-9]{64}', sha) or not issues:
        return None
    day = report.get('lastDocumentDate') or 'не определена'
    marker = f'<!-- ttgt-parser-review:{sha} -->'
    title = f'Замены: требуется проверка ({safe(day, 40)})'
    lines = [marker, '', 'Лист не опубликован: есть неразрешённые изменения.',
             f'Дата: {safe(day, 40)}', f'SHA-256 PDF: {sha}',
             f'Версия парсера: {safe(report.get("parserVersion", ""), 30)}', '',
             'Коды причин:']
    lines.extend('    ' + safe(issue.get('code', ''), 80)
                 + (' / строка ' + str(issue['row']) if isinstance(issue.get('row'), int) else '')
                 for issue in issues[:100])
    for item in report.get('reviewDetails', [])[:100]:
        lines += ['', '    Строка ' + safe(item.get('row', ''), 10)
                  + ' · группа ' + safe(item.get('group', ''), 30)
                  + ' · пара ' + safe(item.get('pair', ''), 10)
                  + ' · ' + safe(item.get('code', ''), 80)]
        pairs = item.get('candidatePairs', [])
        if item.get('code') == 'original_pair_mismatch' and isinstance(pairs, list):
            labels = [str(n) for n in pairs[:20] if type(n) is int and 1 <= n <= 99]
            if labels:
                lines.append('    Возможные номера пар в основной базе: ' + ', '.join(labels))
                lines.append('    Требуется подтверждение; номер пары автоматически не изменён.')
                if re.fullmatch(r'[0-9a-f]{64}', str(item.get('rowSha256', ''))):
                    lines.append('    SHA-256 строки: ' + item['rowSha256'])
                if re.fullmatch(r'sha256:[0-9a-f]{64}', str(report.get('approvalBaseVersion', ''))):
                    lines.append('    Версия основной базы: ' + report['approvalBaseVersion'])
        for subject in item.get('subjects', [])[:20]:
            lines.append('    ' + safe(subject.get('field', ''), 10)
                         + ': ' + safe(subject.get('printed', '')))
            names = subject.get('candidates', [])[:10]
            lines.append('    Возможные соответствия: '
                         + (safe('; '.join(names), 500) if names else 'нет'))
    shadow = report.get('subjectShadow')
    if isinstance(shadow, dict) and shadow.get('status') == 'observed' and shadow.get('details'):
        lines += ['', 'Теневой эксперимент 3.0 (не изменяет расписание):']
        for item in shadow['details'][:30]:
            lines.append('    Строка ' + safe(item['row'], 10) + ': ' + safe(item['printed']))
            for candidate in item.get('ranked', [])[:3]:
                proposed = candidate['subjectId'] == item.get('proposedSubjectId')
                lines.append('      ' + safe(candidate['name']) + ' — ' +
                             safe(candidate['score'], 4) + '%' +
                             (' (экспериментальный кандидат)' if proposed else ''))
            if not item.get('ranked'):
                lines.append('      Нет подтверждённых кандидатов в контексте группы и преподавателя.')
    lines += ['', 'Последняя подтверждённая версия сохранена.',
              'После исправления очередная плановая проверка повторно обработает PDF.']
    return title, '\n'.join(lines)[:50000], marker


def publish(report, api):
    issue = issue_for(report)
    if issue is None:
        return 'not_needed'
    title, body, marker = issue
    # List all states, without search indexing delays; a closed issue is still
    # a record of this exact PDF. Only our bot's marker is trusted.
    for page in api('list'):
        for old in page:
            if (not old.get('pull_request') and (old.get('user') or {}).get('login') == BOT
                    and marker in (old.get('body') or '')):
                # A newer parser can reveal different errors in the same PDF.
                # Refresh the open issue instead of suppressing useful diagnostics.
                if (old.get('state') == 'open' and type(old.get('number')) is int
                        and old.get('body') != body):
                    api('update', number=old['number'], title=title, body=body)
                    return 'updated'
                return 'existing'
    api('create', title=title, body=body)
    return 'created'


def github_api(action, **fields):
    endpoint = f'repos/{REPO}/issues'
    if action == 'list':
        result = subprocess.run(['gh', 'api', '--paginate', '--slurp',
                                 endpoint + '?state=all&per_page=100'],
                                check=True, capture_output=True, text=True)
        return json.loads(result.stdout)
    if action == 'create':
        subprocess.run(['gh', 'api', '--method', 'POST', endpoint, '--input', '-'],
                       input=json.dumps(fields, ensure_ascii=False), text=True,
                       check=True, capture_output=True)
        return None
    if action == 'update':
        number = fields.pop('number')
        subprocess.run(['gh', 'api', '--method', 'PATCH', f'{endpoint}/{number}', '--input', '-'],
                       input=json.dumps(fields, ensure_ascii=False), text=True,
                       check=True, capture_output=True)
        return None
    raise ValueError('unsupported API operation')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    print('Parser review issue:', publish(json.loads(args.report.read_bytes()), github_api))


if __name__ == '__main__':
    main()

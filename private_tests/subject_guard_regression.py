"""Exercise the guarded candidate through the real PDF pipeline, offline.

Patch only inside this separate process; no production imports or repository
writes. Preserve the authoritative resolver for the candidate's prior stages.
"""
import argparse
from contextlib import contextmanager
import copy
from pathlib import Path
import sys
from unittest.mock import patch
from weakref import WeakKeyDictionary

from scripts.resolve import Reference,Review
from scripts.real_fixtures import (archive_environment,official_environment,execute,
                                   ARCHIVE_TESTS,OFFICIAL_TESTS)
from scripts.subject_similarity import assess
from scripts.subject_similarity_v3 import GuardedMatcher
from private_tests import synthetic_benchmark


@contextmanager
def isolated_candidate():
    original=Reference.replacement_subject
    matchers=WeakKeyDictionary()
    def guarded(self,text,semester,group,teachers,*,printed_teachers=False):
        if self not in matchers:
            # The copied reference has the authoritative original method
            # bound as an instance attribute, avoiding recursive patch calls.
            proxy=copy.copy(self)
            proxy.replacement_subject=original.__get__(proxy,Reference)
            matchers[self]=GuardedMatcher(proxy)
        matcher=matchers[self]
        old=assess(matcher.reference,text,semester,group,teachers,
                   printed_teachers=printed_teachers)
        result=matcher.choose(text,semester,group,teachers,
                   printed_teachers=printed_teachers,previous=old)
        if result['subjectId'] is not None:return result['subjectId']
        if result['method']=='complete_catalog_word_conflict':
            raise Review('subject_content_conflict')
        raise Review(old['error'] or 'unknown_subject')
    with patch.object(Reference,'replacement_subject',guarded):
        yield


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fixtures',type=Path,required=True)
    p.add_argument('--reference',type=Path,required=True)
    p.add_argument('--suite',choices=('real','synthetic'),required=True)
    p.add_argument('--corpus',type=Path)
    p.add_argument('--report',type=Path)
    a=p.parse_args()
    with isolated_candidate():
        if a.suite=='real':
            archive=execute(ARCHIVE_TESTS,archive_environment(a.fixtures))
            official=execute(OFFICIAL_TESTS,official_environment(a.fixtures,a.reference))
            if not (archive and official):raise SystemExit('Guarded real-PDF regression failed')
        else:
            if a.corpus is None or a.report is None:p.error('corpus and report required')
            with patch.object(sys,'argv',['synthetic_benchmark','--fixtures',str(a.fixtures),
                   '--reference',str(a.reference),'--corpus',str(a.corpus),'--report',str(a.report)]):
                synthetic_benchmark.main()

if __name__=='__main__':main()

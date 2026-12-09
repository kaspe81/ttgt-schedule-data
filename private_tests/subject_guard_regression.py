"""Exercise the actual guarded resolver mode through isolated PDF pipelines."""
import argparse
import os
from pathlib import Path
import sys
from unittest.mock import patch
from scripts.real_fixtures import (archive_environment,official_environment,execute,
                                   ARCHIVE_TESTS,OFFICIAL_TESTS)
from private_tests import synthetic_benchmark


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fixtures',type=Path,required=True)
    p.add_argument('--reference',type=Path,required=True)
    p.add_argument('--suite',choices=('real','synthetic'),required=True)
    p.add_argument('--subject-mode',choices=('guarded','keyword'),default='guarded')
    p.add_argument('--layout-mode',choices=('strict','adaptive'),default='strict')
    p.add_argument('--corpus',type=Path)
    p.add_argument('--report',type=Path)
    a=p.parse_args()
    with patch.dict(os.environ, {'TTGT_TEST_SUBJECT_MODE': a.subject_mode,
                                 'TTGT_TEST_LAYOUT_MODE': a.layout_mode}):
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

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.local_diagnostics import error_details


class DiagnosticTests(unittest.TestCase):
    def test_real_busy_error_is_identified_without_sql_or_exception_text(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            path=Path(folder)/'ledger'
            with closing(sqlite3.connect(path)) as first,closing(sqlite3.connect(path,timeout=0)) as second:
                first.execute('CREATE TABLE example (id INTEGER)');first.commit();first.execute('BEGIN EXCLUSIVE')
                try:second.execute('SELECT * FROM example').fetchall()
                except sqlite3.OperationalError as exc:
                    result=error_details(exc,ROOT)
                    self.assertEqual(result['sqlite_errorname'],'SQLITE_BUSY')
                    self.assertEqual(result['category'],'database_busy')
                    self.assertNotIn('SELECT',json.dumps(result))
                else:self.fail('Expected database contention')
                finally:first.rollback()

    def test_private_exception_values_are_never_logged(self):
        try:raise RuntimeError('fixture-private-token-or-case-text')
        except RuntimeError as exc:result=error_details(exc,ROOT)
        self.assertNotIn('fixture-private',json.dumps(result))
        self.assertEqual(result['exception_type'],'RuntimeError')
        self.assertTrue(result['frames'])


if __name__=='__main__':unittest.main()

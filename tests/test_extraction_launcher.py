from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]


class LauncherTests(unittest.TestCase):
    def test_managed_foreground_logs_and_propagates_worker_failure(self):
        for exit_code in (0,3):
            with self.subTest(exit_code=exit_code),tempfile.TemporaryDirectory(dir=ROOT) as directory:
                workspace=Path(directory);binary=workspace/'.venv/bin/python';binary.parent.mkdir(parents=True)
                binary.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "fixture-worker"\nexit '+str(exit_code)+'\n')
                binary.chmod(0o700)
                run=workspace/'data/runs/kb-extraction-500-v001';run.mkdir(parents=True)
                result=subprocess.run(['bash',str(ROOT/'scripts/run-extraction-500.sh'),'start','--foreground'],
                    env={**os.environ,'VNLEGAL_WORKSPACE':str(workspace)},capture_output=True,text=True,timeout=10)
                self.assertEqual(result.returncode,exit_code)
                self.assertEqual(result.stdout,'fixture-worker\n')
                self.assertEqual((run/'worker.log').read_text(),'fixture-worker\n')


if __name__=='__main__':unittest.main()

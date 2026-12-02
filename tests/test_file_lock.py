"""Exercise actual inter-process exclusion and release on the host platform."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE / 'src'))
from vnlegal.file_lock import acquire, release


class FileLockTests(unittest.TestCase):
    def test_second_process_is_excluded_and_can_acquire_after_release(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'driver.lock'
            script = """
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / 'src'))
from vnlegal.file_lock import acquire, release
with open(sys.argv[2], 'a') as stream:
    try:
        acquire(stream)
    except BlockingIOError:
        raise SystemExit(2)
    release(stream)
"""
            with path.open('a') as stream:
                acquire(stream)
                blocked = subprocess.run([sys.executable, '-c', script, str(CODE), str(path)],
                                         capture_output=True, timeout=15)
                self.assertEqual(blocked.returncode, 2, blocked.stderr)
                release(stream)
            available = subprocess.run([sys.executable, '-c', script, str(CODE), str(path)],
                                       capture_output=True, timeout=15)
            self.assertEqual(available.returncode, 0, available.stderr)


if __name__ == '__main__':
    unittest.main()

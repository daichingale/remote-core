import csv
from pathlib import Path
import tempfile
import unittest

from metrics_log import MetricsLog


class MetricsLogTest(unittest.TestCase):
    def test_creates_csv_without_overwriting_existing_metrics(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test.csv'
            with MetricsLog(path, ('p50_ms', 'p95_ms', 'samples')) as log:
                log.add(11.2, 15.9, 120)
            with path.open(encoding='utf-8', newline='') as saved:
                heading, row = list(csv.reader(saved))
            self.assertEqual(heading, ['utc', 'p50_ms', 'p95_ms', 'samples'])
            self.assertEqual(row[1:], ['11.2', '15.9', '120'])
            with self.assertRaises(FileExistsError):
                MetricsLog(path, ('different',))

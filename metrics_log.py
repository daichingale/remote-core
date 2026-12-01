"""Session measurements without frames, codes, addresses, or keystrokes."""

import csv
from datetime import datetime, timezone
from threading import Lock


class MetricsLog:
    def __init__(self, path, columns):
        self.file = path.open('x', encoding='utf-8', newline='')
        try:
            self.writer = csv.writer(self.file)
            self.writer.writerow(('utc', *columns))
            self.file.flush()
        except OSError:
            self.file.close()
            raise
        self.lock = Lock()

    def __enter__(self):
        return self

    def add(self, *values):
        with self.lock:
            self.writer.writerow((datetime.now(timezone.utc).isoformat(timespec='milliseconds'), *values))
            self.file.flush()

    def __exit__(self, *exc):
        with self.lock:
            self.file.close()

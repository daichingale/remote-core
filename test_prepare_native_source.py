import unittest

from prepare_native_source import EDITS, isolate


class SourceIsolationTest(unittest.TestCase):
    def test_changes_only_identity_and_discovery_default(self):
        pristine = '\n'.join([*(original for original, _ in EDITS), 'unrelated content'])
        isolated = isolate(pristine)
        self.assertEqual(isolated, '\n'.join([*(replacement for _, replacement in EDITS), 'unrelated content']))
        self.assertEqual(isolate(isolated), isolated)

    def test_declines_changed_or_ambiguous_upstream_source(self):
        with self.assertRaises(ValueError):
            isolate('unknown version')
        with self.assertRaises(ValueError):
            isolate('\n'.join([*(original for original, _ in EDITS), EDITS[0][0]]))

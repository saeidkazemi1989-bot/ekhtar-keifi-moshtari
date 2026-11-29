import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from src import incremental


class IncrementalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = Path(self.temp.name) / 'mapping.sqlite3'
        self.calls = []
        def enrich(frame, mapper):
            self.calls.append(list(frame['serial']))
            return pd.DataFrame([{'سریال اخطار': int(r.serial), 'محصول': r.product, 'تعداد': r.qty} for r in frame.itertuples()])
        patcher = patch.object(incremental, 'enrich_warnings', side_effect=enrich)
        patcher.start(); self.addCleanup(patcher.stop)

    def test_new_changed_removed_reordered_and_reused(self):
        old = pd.DataFrame([{'serial':1,'product':'الف','qty':5},{'serial':2,'product':'ب','qty':2}])
        first, reused, computed = incremental.enrich_cached(old, None, 'one', self.cache)
        self.assertEqual((reused, computed), (0, 2))
        current = pd.DataFrame([{'serial':2,'product':'تغییر','qty':2},{'serial':3,'product':'پ','qty':3},{'serial':1,'product':'الف','qty':5}])
        output, reused, computed = incremental.enrich_cached(current, None, 'one', self.cache)
        self.assertEqual((reused, computed), (1, 2))
        self.assertEqual(output['سریال اخطار'].tolist(), [2,3,1])
        self.assertEqual(output['محصول'].tolist(), ['تغییر','پ','الف'])
        self.assertEqual(self.calls[-1], [2,3])
        only, reused, computed = incremental.enrich_cached(current.iloc[[0]], None, 'one', self.cache)
        self.assertEqual((reused,computed), (1,0))
        self.assertEqual(len(only), 1)  # removed rows are not added from the cache
        _, reused, computed = incremental.enrich_cached(current, None, 'new-dependencies', self.cache)
        self.assertEqual((reused,computed), (0,3))

    def test_float_precision_survives_cache_roundtrip(self):
        amount = 1.2345678901234567
        frame = pd.DataFrame([{'serial':5,'product':'آزمایش','qty':amount}])
        incremental.enrich_cached(frame, None, 'one', self.cache)
        result, reused, computed = incremental.enrich_cached(frame, None, 'one', self.cache)
        self.assertEqual((reused, computed), (1, 0))
        self.assertEqual(result.iloc[0]['تعداد'], amount)

    def test_cache_corruption_falls_back_to_real_computation(self):
        self.cache.write_bytes(b'not sqlite')
        frame = pd.DataFrame([{'serial':4,'product':'س','qty':2}])
        result, reused, computed = incremental.enrich_cached(frame, None, 'one', self.cache)
        self.assertEqual((reused,computed), (0,1))
        self.assertEqual(result.iloc[0]['سریال اخطار'], 4)

    def test_namespace_uses_content_not_filename_and_invalidates_changed_dependency(self):
        first = Path(self.temp.name) / 'old.xlsx'
        second = Path(self.temp.name) / 'new.xlsx'
        first.write_bytes(b'abc'); second.write_bytes(b'abc')
        frame = pd.DataFrame([{'x':1}])
        a = incremental.mapping_namespace(frame, [first])
        self.assertEqual(a, incremental.mapping_namespace(frame, [second]))
        second.write_bytes(b'abd')
        self.assertNotEqual(a, incremental.mapping_namespace(frame, [second]))
        self.assertNotEqual(a, incremental.mapping_namespace(frame.rename(columns={'x':'y'}), [first]))


class QueueTests(unittest.TestCase):
    def test_repeated_watch_does_not_queue_same_input(self):
        import serve
        saved = dict(serve.BUILD_STATE)
        fingerprint, pending = serve.BUILD_FINGERPRINT, serve.BUILD_PENDING
        self.addCleanup(lambda: serve.BUILD_STATE.update(saved))
        self.addCleanup(setattr, serve, 'BUILD_FINGERPRINT', fingerprint)
        self.addCleanup(setattr, serve, 'BUILD_PENDING', pending)
        serve.BUILD_STATE.update(state='idle')
        serve.BUILD_FINGERPRINT = None; serve.BUILD_PENDING = False
        with tempfile.TemporaryDirectory() as tmp, patch.object(serve, 'BUILD_LOG', Path(tmp) / 'log'), \
             patch.object(serve.storage, 'fingerprint', return_value={'input':1}) as fp, \
             patch.object(serve.threading, 'Thread') as thread:
            self.assertTrue(serve._start_build('upload'))
            self.assertFalse(serve._start_build('watch'))
            self.assertFalse(serve.BUILD_PENDING)
            self.assertEqual(thread.call_count, 1)
            fp.return_value = {'input':2}
            self.assertFalse(serve._start_build('upload'))
            self.assertTrue(serve.BUILD_PENDING)


if __name__ == '__main__':
    unittest.main()

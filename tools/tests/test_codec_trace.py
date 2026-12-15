# SPDX-License-Identifier: Apache-2.0
"""Correlate codec ownership against synthetic logs and the December 15 capture."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / 'scout_codec_trace.py'
CAPTURE = Path(__file__).resolve().parents[4] / 'Diagnostics/device/ux-20261215-080725'


def field(text, key):
    prefix = key + ':'
    for line in text.splitlines():
        if line.startswith(prefix):
            return line.split(':', 1)[1].strip()
    raise AssertionError(f'missing {key}\n{text}')


def fence(ts, pid=50, tid=70):
    return (f'{ts} {pid:5d} {tid:5d} W C2MtkBufferManager: '
            '[0xB40000775A290A40] fetchNewBlock: wait fence 0x0xb4000076fa2924d0 failed. ret 110')


class CodecTraceTest(unittest.TestCase):
    def run_trace(self, text, *extra):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / 'log.txt'
        path.write_text(text)
        run = subprocess.run([sys.executable, str(TOOL), str(path), *extra],
                             capture_output=True, text=True, timeout=60)
        return run

    def test_usage(self):
        run = subprocess.run([sys.executable, str(TOOL)], capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(run.stdout, '')
        missing = subprocess.run([sys.executable, str(TOOL), 'no-such-codec-log'],
                                 capture_output=True, text=True, timeout=10)
        self.assertEqual(missing.returncode, 1)
        self.assertIn('unreadable', missing.stderr)

    def test_missing_logcat_is_not_quiet(self):
        run = self.run_trace('  12-15 07:00:02.000 090 -video -state=10166:"video"')
        self.assertEqual(run.returncode, 1)
        self.assertIn('No threadtime logcat', run.stderr)
        self.assertNotIn('quiet', run.stdout)

    def test_prompt_release_stays_quiet(self):
        lines = [
            '12-15 07:00:00.100  1662  1703 I am_proc_start: [0,100,10166,dev.example.player,next-top-activity,{}]',
            fence('12-15 07:00:01.100'),
            fence('12-15 07:00:01.200'),
            fence('12-15 07:00:01.300'),
            '  12-15 07:00:01.000 090 +video +state=10166:"video"',
            '  12-15 07:00:02.000 090 -video -state=10166:"video"',
            '12-15 07:00:02.100    50 29696 D C2MtkVdec: [0xB40000768A2969F0] onRelease',
            '12-15 07:00:02.110   100 29684 I MediaCodec: [c2.mtk.avc.decoder] setting surface generation to 1',
            '12-15 07:00:02.120    50 29696 D C2MtkBufferManager: [0xB40000775A290A40] stopFetchThread, BM fetch thread join',
            '12-15 07:00:02.140    50    70 D C2MtkBufferManager: C2MtkBMFetchThread terminated',
        ]
        run = self.run_trace('\n'.join(lines) + '\n')
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        self.assertEqual(run.stderr, '')
        self.assertEqual(field(run.stdout, 'verdict'), 'quiet')
        self.assertEqual(field(run.stdout, 'frameworks-teardown'), 'unchanged')

    def test_polling_after_stop_correlates_owner_freeze_and_doze(self):
        lines = [
            '12-15 07:00:00.100  1662  1703 I am_proc_start: [0,100,10166,dev.example.player,next-top-activity,{}]',
            '12-15 07:00:00.200  1662  1959 I am_freeze: [100,dev.example.player]',
            '12-15 07:00:00.400  1662  1959 I am_unfreeze: [100,dev.example.player,1]',
            '  12-06 23:00:00.000 086 +video +state=10166:"video"',
            '  12-06 23:00:04.000 086 -video -state=10166:"video"',
            '  12-15 07:00:01.000 090 +video +state=10166:"video"',
            '  12-15 07:00:01.100 090 +longwake=u0a166:"ExoPlayer:WakeLockManager"',
            '    12-15 07:00:01 addResource(pid 100, uid 10166 clientId -42, resources non-secure-codec/hw-video-codec:[]:1 )',
            '    12-15 07:00:01 addResource(pid 100, uid 10166 clientId -42, resources battery/hw-video-codec:[]:1 )',
            '    12-15 07:00:01 addResource(pid 100, uid 10166 clientId -7, resources non-secure-codec/sw-audio-codec:[]:1 )',
            '    12-15 07:00:01 addResource(pid 100, uid 10166 clientId -9, resources non-secure-codec/sw-video-codec:[]:1 )',
            '    12-15 07:00:01 removeResource(pid 100, uid 10166 clientId -9)',
            '12-15 07:00:04.900   100   100 I surfaceview_callback: [SV[1 PlayerActivity],surfaceDestroyed]',
            '  12-15 07:00:05.000 090 -video -state=10166:"video"',
            '  12-15 07:00:05.050 090 -longwake=u0a166:"ExoPlayer:WakeLockManager"',
            '    12-15 07:00:05 removeResource(pid 100, uid 10166 clientId -42, resources battery/hw-video-codec:[]:1 )',
            '12-15 07:00:05.200  1662  1693 I PowerManagerService: Going to sleep due to timeout (uid 1000)',
            '12-15 07:00:05.210  1662  1662 I screen_toggled: 0',
            fence('12-15 07:00:05.400'),
            fence('12-15 07:00:05.600'),
            '12-15 07:00:06.000  1662  1959 I am_freeze: [100,dev.example.player]',
            fence('12-15 07:00:06.100'),
            fence('12-15 07:00:06.200'),
            fence('12-15 07:00:06.300'),
            fence('12-15 07:00:06.400'),
            fence('12-15 07:00:06.500'),
            '12-15 07:00:06.500    50    70 D C2MtkBufferManager: over 5000ms not request from VCodec but callback hooked, slow BM fetch thread. Last get time was 1500ms ago, block status(0, 2, 10).',
            '12-15 07:00:06.600    50    70 W C2BqBuffer: last successful dequeue was 1600000 us ago, 0 consecutive failures',
            fence('12-15 07:00:06.600'),
            fence('12-15 07:00:06.700'),
            fence('12-15 07:00:06.800'),
            '12-15 07:00:06.900  1662  2071 I am_foreground_service_stop: [0,dev.example.player/.feature.player.service.PlayerService,1,STOP_FOREGROUND]',
            '12-15 07:00:07.200  1662  1959 I am_unfreeze: [100,dev.example.player,9]',
            '    12-15 07:00:07 removeResource(pid 100, uid 10166 clientId -42)',
            '    12-15 07:00:07 removeResource(pid 100, uid 10166 clientId -7)',
            '    12-15 07:00:07 markClientForPendingRemoval(pid 100, clientId -42)',
            '12-15 07:00:07.300    50 29696 D C2MtkVdec: [0xB40000768A2969F0] onRelease',
            '12-15 07:00:07.310   100 29684 I MediaCodec: [c2.mtk.avc.decoder] setting surface generation to 3',
            '12-15 07:00:07.330   100 29814 I MediaCodec: [c2.android.aac.decoder] setting surface generation to 1',
            '12-15 07:00:07.320    50 29696 D C2MtkBufferManager: [0xB40000775A290A40] stopFetchThread, BM fetch thread join',
            '12-15 07:00:07.350    50    70 D C2MtkBufferManager: C2MtkBMFetchThread terminated',
            '12-15 07:00:07.360    50 29696 V C2MtkVdec: Number of instances decreased to 0(c2.mtk.avc.decoder)',
            '12-15 07:00:07.500  1662  1973 I PowerManagerService: Waking up from Dozing (uid=1000, reason=WAKE_REASON_POWER_BUTTON)',
            '12-15 07:00:07.500  1662  1662 I screen_toggled: 1',
        ]
        run = self.run_trace('\n'.join(lines) + '\n')
        self.assertEqual(run.returncode, 2, run.stderr + run.stdout)
        self.assertEqual(run.stderr, '')
        out = run.stdout
        self.assertEqual(field(out, 'verdict'), 'polling-after-stop')
        self.assertEqual(field(out, 'frameworks-teardown'), 'unchanged')
        self.assertEqual(field(out, 'series 1 codec'), 'c2.mtk.avc.decoder')
        self.assertEqual(field(out, 'series 1 owner-pid'), '100')
        self.assertEqual(field(out, 'series 1 owner-uid'), '10166')
        self.assertEqual(field(out, 'series 1 owner-package'), 'dev.example.player')
        self.assertEqual(field(out, 'series 1 client-id'), '-42')
        self.assertEqual(field(out, 'series 1 worker-pid'), '50')
        self.assertEqual(field(out, 'series 1 worker-tid'), '70')
        self.assertEqual(field(out, 'series 1 worker-frozen'), 'no')
        self.assertEqual(field(out, 'series 1 retries'), '10')
        self.assertEqual(field(out, 'series 1 retries-before-freeze'), '2')
        self.assertEqual(field(out, 'series 1 retries-while-frozen'), '8')
        self.assertEqual(field(out, 'series 1 retries-after-thaw'), '0')
        self.assertEqual(field(out, 'series 1 doze-retries'), '10')
        self.assertEqual(field(out, 'series 1 screen-off-retries'), '10')
        self.assertEqual(field(out, 'series 1 stop-video'), '12-15 07:00:05.000')
        self.assertEqual(field(out, 'series 1 stop-wakelock'), '12-15 07:00:05.050')
        self.assertEqual(field(out, 'series 1 stop-implied'), '12-15 07:00:05.000')
        self.assertEqual(field(out, 'series 1 surface-destroyed'), '12-15 07:00:04.900')
        self.assertEqual(field(out, 'series 1 stop-to-terminate-ms'), '30')
        self.assertEqual(field(out, 'series 1 stop-to-release-s'), '2.3')
        self.assertEqual(field(out, 'series 1 suspend-residency'), 'unmeasured')
        self.assertEqual(field(out, 'series 1 block-status'), '0,2,10')
        self.assertEqual(field(out, 'series 1 last-get-ms-max'), '1500')
        self.assertIn('Frameworks teardown stays unchanged', field(out, 'series 1 finding'))
        for banned in ('suppress', 'reclaim', 'lower the timeout'):
            self.assertNotIn(banned, out)

    def test_polling_after_release(self):
        lines = [
            '12-15 07:00:05.000    50 29696 D C2MtkVdec: [0xCOMP] onRelease',
            '12-15 07:00:05.010    50 29696 D C2MtkBufferManager: [0xBLOCK] stopFetchThread',
            '12-15 07:00:05.020    50    70 D C2MtkBufferManager: C2MtkBMFetchThread terminated',
        ]
        lines += [fence(f'12-15 07:00:08.{n:03d}') for n in range(0, 1000, 100)]
        run = self.run_trace('\n'.join(lines) + '\n')
        self.assertEqual(run.returncode, 2, run.stdout)
        self.assertEqual(field(run.stdout, 'verdict'), 'polling-after-release')
        self.assertEqual(field(run.stdout, 'frameworks-teardown'), 'unchanged')
        self.assertIn('vendor fetch thread', field(run.stdout, 'series 1 finding'))

    def test_december_15_capture(self):
        if not (CAPTURE / 'all.log').is_file():
            self.skipTest('December 15 capture is not on this machine')
        run = subprocess.run([sys.executable, str(TOOL), '--capture', str(CAPTURE)],
                             capture_output=True, text=True, timeout=90)
        self.assertEqual(run.returncode, 2, run.stderr + run.stdout[:2000])
        self.assertEqual(run.stderr, '')
        out = run.stdout
        self.assertEqual(field(out, 'verdict'), 'polling-after-stop')
        self.assertEqual(field(out, 'series-count'), '1')
        self.assertEqual(field(out, 'frameworks-teardown'), 'unchanged')
        self.assertEqual(field(out, 'series 1 worker-pid'), '4572')
        self.assertEqual(field(out, 'series 1 worker-tid'), '29707')
        self.assertEqual(field(out, 'series 1 block'), '0xB40000775A290A40')
        self.assertEqual(field(out, 'series 1 fence'), '0x0xb4000076fa2924d0')
        self.assertEqual(field(out, 'series 1 ret'), '110')
        self.assertEqual(field(out, 'series 1 retries'), '3320')
        self.assertEqual(field(out, 'series 1 first'), '12-15 07:36:41.083')
        self.assertEqual(field(out, 'series 1 last'), '12-15 07:41:55.296')
        self.assertEqual(field(out, 'series 1 rate-per-s'), '10.6')
        self.assertEqual(field(out, 'series 1 last-get-ms-max'), '2030076')
        self.assertEqual(field(out, 'series 1 block-status'), '0,2,10')
        self.assertEqual(field(out, 'series 1 owner-pid'), '29623')
        self.assertEqual(field(out, 'series 1 owner-uid'), '10166')
        self.assertEqual(field(out, 'series 1 owner-package'), 'dev.anilbeesetti.nextplayer')
        self.assertEqual(field(out, 'series 1 codec'), 'c2.mtk.avc.decoder')
        self.assertEqual(field(out, 'series 1 client-id'), '-5476376659836546288')
        self.assertEqual(field(out, 'series 1 stop-video'), '12-15 07:08:07.573')
        self.assertEqual(field(out, 'series 1 stop-wakelock'), '12-15 07:08:04.482')
        self.assertEqual(field(out, 'series 1 surface-destroyed'), '12-15 07:08:04.349')
        self.assertEqual(field(out, 'series 1 release'), '12-15 07:41:55.353')
        self.assertEqual(field(out, 'series 1 fetch-terminated'), '12-15 07:41:55.379')
        self.assertEqual(field(out, 'series 1 stop-to-terminate-ms'), '23')
        self.assertEqual(field(out, 'series 1 retries-before-freeze'), '746')
        self.assertEqual(field(out, 'series 1 retries-while-frozen'), '2573')
        self.assertEqual(field(out, 'series 1 retries-after-thaw'), '1')
        self.assertEqual(field(out, 'series 1 worker-frozen'), 'no')
        self.assertEqual(field(out, 'series 1 suspend-entries'), '0')
        self.assertEqual(field(out, 'series 1 suspend-residency'), 'unmeasured')
        self.assertGreater(int(field(out, 'series 1 doze-retries')), int(field(out, 'series 1 awake-retries')))
        self.assertGreater(int(field(out, 'series 1 idle-hooks')), 100)
        implied = field(out, 'series 1 stop-implied')
        self.assertTrue(implied.startswith('12-15 07:08:04.'), implied)
        release_gap = float(field(out, 'series 1 stop-to-release-s'))
        self.assertGreater(release_gap, 2000)
        self.assertLess(release_gap, 2100)
        self.assertIn('Frameworks teardown stays unchanged', field(out, 'series 1 finding'))


if __name__ == '__main__':
    unittest.main()

import math
import runpy
import shutil
from pathlib import Path
from struct import iter_unpack, pack
from tempfile import TemporaryDirectory
import unittest
import wave

from replay_metrics import real_time_factor, turn_gap_seconds


ROOT = Path(__file__).resolve().parent
GPU = runpy.run_path(str(ROOT / 'gpu-replay.py'))
FIXTURES = runpy.run_path(str(ROOT / 'gpu-fixtures.py'))


class ReplayMetricsTest(unittest.TestCase):
    def test_first_audio_uses_first_of_two_sustained_frames(self):
        frames = [dict(seq=i, rms=rms, output_start_sample=i * 3200,
                       ready_monotonic_ns=2_000_000_000 + i * 125_000_000)
                  for i, rms in enumerate((0.5, 0.009, 0.01, 0.02))]
        first_audio = GPU['candidate_ttfa']
        self.assertIsNone(first_audio(frames[:-1], 1_000_000_000))
        self.assertEqual(first_audio(frames, 1_000_000_000), dict(
            seq=2, output_start_sample=6400, ready_seconds=1.25,
            confirmation_ready_seconds=1.375))

    def test_turn_gap_uses_sustained_speech_bounds_and_keeps_overlap(self):
        silence = b'\0\0' * 240
        loud = pack('<h', 1000) * 240
        bounds = FIXTURES['speech_bounds']
        for reply_window, gap in ((7, -0.01), (8, 0), (10, 0.02)):
            with self.subTest(gap=gap):
                _, caller_end = bounds(loud + silence * 4 + loud * 3 + silence + loud)
                reply_start, _ = bounds(silence * reply_window + loud * 3)
                self.assertAlmostEqual(turn_gap_seconds(caller_end, reply_start, 24000), gap)

    def test_rtf_divides_by_input_duration_not_output_or_sample_count(self):
        self.assertAlmostEqual(real_time_factor(0.2, 9600, 24000), 0.5)
        self.assertAlmostEqual(real_time_factor(0.8, 9600, 24000), 2.0)

    def test_mulaw_round_trip_preserves_duration_and_quantizes_pcm(self):
        ffmpeg = shutil.which('ffmpeg')
        self.assertIsNotNone(ffmpeg, 'FFmpeg is required for the codec test')
        samples = [round(12000 * math.sin(2 * math.pi * i / 24)) for i in range(2400)]
        with TemporaryDirectory() as directory:
            scratch = Path(directory)
            source = scratch / 'source.wav'
            with wave.open(str(source), 'wb') as wav:
                wav.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
                wav.writeframes(pack('<2400h', *samples))
            decoded = FIXTURES['convert_pcm'](source, ffmpeg, scratch, True)
            encoded = (scratch / 'telephone.wav').read_bytes()
        fmt = encoded.index(b'fmt ') + 8
        self.assertEqual(encoded[fmt:fmt + 8], pack('<HHI', 7, 1, 8000))
        values = [value for value, in iter_unpack('<h', decoded)]
        self.assertEqual(len(values), len(samples))
        errors = [a - b for a, b in zip(values[240:-240], samples[240:-240])]
        self.assertGreater(max(map(abs, errors)), 0)
        self.assertLess(math.sqrt(sum(e * e for e in errors) / len(errors)), 400)

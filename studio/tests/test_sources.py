import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from studio.sources import SourceError, prepare_clip, shifted_audio, youtube_url


class SourceTests(unittest.TestCase):
    def test_video_urls_normalize_without_preserving_tracking_or_credentials(self):
        expected = "https://www.youtube.com/watch?v=lMiyjHbP60k"
        self.assertEqual(youtube_url("https://youtu.be/lMiyjHbP60k?si=example"), expected)
        self.assertEqual(youtube_url("https://www.youtube.com/watch?v=lMiyjHbP60k&list=example"), expected)
        for value in ("https://127.0.0.1/watch?v=lMiyjHbP60k", "file:///etc/passwd", "https://youtube.com.evil.example/watch?v=lMiyjHbP60k", "https://user:pass@youtube.com/watch?v=lMiyjHbP60k"):
            with self.assertRaises(ValueError):
                youtube_url(value)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
    def test_crop_respects_nonzero_source_offset(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sr = 44100
            t = np.arange(sr) / sr
            samples = np.concatenate([np.sin(2*np.pi*220*t), np.sin(2*np.pi*440*t)]) * .2
            sf.write(root / "source.wav", samples, sr)
            prepare_clip(root / "source.wav", root / "clip.wav", 1, .75)
            clip, rate = sf.read(root / "clip.wav", always_2d=True)
            frequency = np.argmax(np.abs(np.fft.rfft(clip[:, 0]))) * rate / len(clip)
            self.assertAlmostEqual(frequency, 440, delta=3)
            self.assertAlmostEqual(len(clip)/rate, .75, places=3)
            self.assertEqual(clip.shape[1], 2)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
    def test_pitch_shift_changes_pitch_and_preserves_duration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sr = 44100
            t = np.arange(sr*2) / sr
            sf.write(root / "source.wav", .2*np.sin(2*np.pi*440*t), sr)
            shifted_audio(root / "source.wav", root / "shifted.wav", 2)
            result, rate = sf.read(root / "shifted.wav", always_2d=True)
            middle = result[rate//2:3*rate//2, 0]
            frequency = np.argmax(np.abs(np.fft.rfft(middle))) * rate / len(middle)
            self.assertAlmostEqual(frequency, 440*2**(2/12), delta=3)
            self.assertAlmostEqual(len(result)/rate, 2, delta=.03)


if __name__ == "__main__":
    unittest.main()

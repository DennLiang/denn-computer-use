import os
import struct
import tempfile
import unittest

from denn_computer_use.capture import capture_screen, encode_png


class PngEncodeTests(unittest.TestCase):
    def test_encode_png_signature_and_dimensions(self):
        data = encode_png(2, 2, bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255]))
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (2, 2))
        self.assertIn(b"IEND", data[-12:])

    def test_encode_png_rejects_wrong_buffer(self):
        with self.assertRaises(ValueError):
            encode_png(2, 2, b"\x00")


@unittest.skipUnless(os.name == "nt", "GDI screen capture is Windows-only")
class ScreenCaptureTests(unittest.TestCase):
    def test_capture_screen_writes_real_png(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "shot.png")
            path, width, height = capture_screen(target)
            self.assertEqual(path, os.path.abspath(target))
            self.assertGreater(width, 0)
            self.assertGreater(height, 0)
            with open(path, "rb") as handle:
                head = handle.read(24)
            self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
            png_w, png_h = struct.unpack(">II", head[16:24])
            self.assertEqual((png_w, png_h), (width, height))
            self.assertGreater(os.path.getsize(path), 1000)


if __name__ == "__main__":
    unittest.main()
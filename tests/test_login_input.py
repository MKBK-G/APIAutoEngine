"""Generated pixels and deterministic word boxes only. No live configuration or OCR."""
import unittest

from PIL import Image, ImageDraw

from core.login_input import InputBlocked, read_field, use_input, ENTERPRISE, GOVERNMENT, PASSWORD


def fixture(size, fields, dark=False):
    bg, ink = (12, 242) if dark else (242, 12)
    image = Image.new("L", size, bg)
    draw = ImageDraw.Draw(image)
    for field in fields:
        draw.rectangle(field.ink, fill=ink)
        x, y, _, _ = field.crop
        draw.line((x, y, x + 10, y), fill=ink)
    return image


def words(text):
    return [[(text, 0, 10)]]


class InputTest(unittest.TestCase):
    def setUp(self):
        self.e = fixture((625, 332), (ENTERPRISE, PASSWORD))
        self.g = fixture((586, 324), (GOVERNMENT,), dark=True)
        self.addCleanup(self.e.close)
        self.addCleanup(self.g.close)

    def test_lanczos_sizes_padding_and_exact_word_order(self):
        sizes = []

        def read(image):
            sizes.append(image.size)
            self.assertEqual(image.getpixel((0, 0)), 242)
            return [[("Ab", 2, 20), ("c!", 22, 38)]]

        self.assertEqual(read_field(self.e, PASSWORD, read), "Abc!")
        self.assertEqual(sizes, [(round(133 * h / 22) + 2*h, round(45 * h / 22) + 2*h)
                                 for h in (32, 44, 56)])

    def test_roles_are_explicit_and_password_always_uses_enterprise_crop(self):
        for role in ("enterprise", "government"):
            calls, accepted = [], []

            def read(image):
                calls.append(image.width)
                if len(calls) <= 3:
                    self.assertEqual(image.getpixel((0, 0)), 242 if role == "enterprise" else 243)
                    return words("0" * 11)
                self.assertEqual(image.getpixel((0, 0)), 242)
                return words("Unit!")

            use_input(role, self.e, self.g if role == "government" else None, read,
                      lambda pair: accepted.append(pair == ("0" * 11, "Unit!")))
            self.assertEqual(accepted, [True])
            self.assertEqual(len(calls), 6)

    def test_mismatch_stops_before_callback(self):
        outputs = iter(["0" * 11] * 3 + ["Ab", "ab", "Ab"])
        with self.assertRaises(InputBlocked):
            use_input("enterprise", self.e, None, lambda _: words(next(outputs)),
                      lambda _: self.fail("unexpected callback"))

    def test_no_masked_text_or_normalization(self):
        for text in ("", " x", "x ", "a b", "a**b", "a...b", "é", "\n"):
            with self.assertRaises(InputBlocked):
                read_field(self.e, PASSWORD, lambda _: words(text))
        for text in ("0" * 10, "０" * 11, "0" * 12, "0" * 10 + "a"):
            with self.assertRaises(InputBlocked):
                read_field(self.e, ENTERPRISE, lambda _: words(text))

    def test_missing_multiple_lines_and_gap_boundary(self):
        for lines in ([], [[]], words("unit") * 2, [[("A", 0, 1), ("B", 11, 20)]]):
            with self.assertRaises(InputBlocked):
                read_field(self.e, PASSWORD, lambda _: lines)

    def test_invalid_dimensions_contrast_and_ink_position(self):
        with self.assertRaises(InputBlocked):
            read_field(self.g, ENTERPRISE, lambda _: words("0" * 11))
        self.e.paste(242, ENTERPRISE.crop)
        with self.assertRaises(InputBlocked):
            read_field(self.e, ENTERPRISE, lambda _: words("0" * 11))
        ImageDraw.Draw(self.e).rectangle((54, 153, 190, 169), fill=12)
        with self.assertRaises(InputBlocked):
            read_field(self.e, ENTERPRISE, lambda _: words("0" * 11))

    def test_no_fallback_or_exception_details(self):
        reads = []
        for role in ("government", "ops", "other"):
            with self.assertRaises(InputBlocked):
                use_input(role, self.e, None, lambda _: reads.append(True),
                          lambda _: self.fail("unexpected callback"))
        self.assertFalse(reads)
        with self.assertRaises(InputBlocked) as caught:
            read_field(self.e, PASSWORD, lambda _: (_ for _ in ()).throw(ValueError("sentinel")))
        self.assertNotIn("sentinel", str(caught.exception))

    def test_consumer_failure_never_retries(self):
        attempts = []
        outputs = iter(["0" * 11] * 3 + ["Unit!"] * 3)

        def stop(_):
            attempts.append(True)
            raise RuntimeError("offline stop")

        with self.assertRaises(RuntimeError):
            use_input("enterprise", self.e, None, lambda _: words(next(outputs)), stop)
        self.assertEqual(attempts, [True])

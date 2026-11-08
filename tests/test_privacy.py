import random
import re
import unittest

from examples.waiter_brain.privacy import mask


def _valid(digits):
    total = 0
    for i, d in enumerate(reversed(digits)):
        total += (d * 2 - 9 if d > 4 else d * 2) if i % 2 else d
    return total % 10 == 0


class MaskTest(unittest.TestCase):
    def test_card_numbers_are_masked(self):
        for card in ("4111 1111 1111 1111", "4111-1111-1111-1111", "4111111111111111", "5500 0000 0000 0004",
                     "3782 822463 10005"):
            with self.subTest(card=card):
                self.assertEqual(mask(f"I'll pay with {card}, thanks"), "I'll pay with [card], thanks")

    def test_card_lengths_13_to_19_digits(self):
        self.assertEqual(mask("4222222222222"), "[card]")        # 13 digits
        self.assertEqual(mask("6304000000000000000"), "[card]")  # 19 digits
        self.assertNotIn("[card]", mask("422222222222"))         # 12 digits: too short
        self.assertNotIn("[card]", mask("63040000000000000000"))  # 20 digits: too long

    def test_card_followed_by_more_digits_is_still_masked(self):
        for text, expected in (("my card is 4111 1111 1111 1111 123", "my card is [card] 123"),
                               ("4111 1111 1111 1111 12/27", "[card] 12/27"),
                               ("card 4111111111111111 12 27", "card [card] 12 27"),
                               ("5500 0000 0000 0004 99", "[card] 99"),
                               ("4111-1111-1111-1111-123", "[card]-123"),
                               ("4111 1111 1111 1111 2 cokes", "[card] 2 cokes")):
            with self.subTest(text=text):
                self.assertEqual(mask(text), expected)

    def test_card_with_double_spaces_or_dots(self):
        self.assertEqual(mask("card 4111  1111 1111 1111 ok"), "card [card] ok")
        self.assertEqual(mask("4111.1111.1111.1111"), "[card]")

    def test_card_with_a_number_typed_before_it(self):
        for text, card in (("2 4532 2936 1588 2081", "4532 2936 1588 2081"),
                           ("123 3401-2715-4484-2186", "3401-2715-4484-2186"),
                           ("table 4 1165  1798  7426  5566  656 2 cokes", "1165  1798  7426  5566  656"),
                           ("table 4 4111 1111 1111 1111", "4111 1111 1111 1111")):
            with self.subTest(text=text):
                out = mask(text)
                self.assertIn("[card]", out)
                for group in re.split(r"\D+", card):
                    if len(group) >= 3:
                        self.assertNotIn(group, out, f"card digits {group} survived: {out!r}")

    def test_quantities_and_table_numbers_next_to_a_card_survive(self):
        self.assertEqual(mask("2 4532 2936 1588 2081"), "2 [card]")
        self.assertEqual(mask("123 3401-2715-4484-2186"), "123 [card]")
        self.assertEqual(mask("table 4 4111 1111 1111 1111"), "table 4 [card]")
        self.assertEqual(mask("0 4111 1111 1111 1111"), "0 [card]")

    def test_wider_separators(self):
        for text in ("4111 - 1111 - 1111 - 1111", "4111   1111 1111 1111", "4111\t1111\t1111\t1111",
                     "4111\n1111\n1111\n1111"):
            with self.subTest(text=text):
                self.assertEqual(mask(text), "[card]")

    def test_no_card_digit_survives_random_context(self):
        rng = random.Random(20261013)
        prefixes = ["", "2 ", "123 ", "table 4 ", "12 27 ", "0 ", "I'd like 3 and my card is "]
        suffixes = ["", " 123", " 12/27", " 2 cokes", " thanks", "-999"]
        for _ in range(3000):
            digits = [rng.randrange(10) for _ in range(15)]
            for check in range(10):  # make it Luhn-valid
                if _valid(digits + [check]):
                    digits.append(check)
                    break
            number = "".join(map(str, digits))
            sep = rng.choice([" ", "-", ".", "  ", " - "])
            card = sep.join(number[k:k + 4] for k in range(0, 16, 4))
            out = mask(rng.choice(prefixes) + card + rng.choice(suffixes))
            for k in range(0, 16, 4):
                self.assertNotIn(number[k:k + 4], out.replace("[card]", " "), f"{card!r} -> {out!r}")

    def test_two_cards_in_one_message(self):
        self.assertEqual(mask("4111 1111 1111 1111 or 5500 0000 0000 0004"), "[card] or [card]")

    def test_phone_numbers_are_masked(self):
        for phone in ("+34 612 345 678", "555-0100", "612345678", "(020) 7946 0958", "+44 20 7946 0958"):
            with self.subTest(phone=phone):
                self.assertEqual(mask(f"call me on {phone} please"), "call me on [phone] please")

    def test_email_addresses_are_masked(self):
        self.assertEqual(mask("write to ana.garcia+web@example.co.uk."), "write to [email].")

    def test_everything_in_one_message(self):
        text = "Card 4111 1111 1111 1111, phone +34 612 345 678, mail ana@example.com"
        self.assertEqual(mask(text), "Card [card], phone [phone], mail [email]")

    def test_ordinary_messages_are_untouched(self):
        for text in ("3 Estrellas please", "Two IPAs and a cola", "Table 12, the ribeye for 2",
                     "The Malbec at €6.50 is lovely", "We'd like to book for 19:30 on 13/10/2026",
                     "I'm allergic to nuts", "1 2 3 4", "12 Estrellas", "2 x 3 colas", "€24.00",
                     "total 1,234.56", "from 10:00-22:00", "on 2026-10-13", "on 13.10.2026",
                     "between 2025-2026"):
            with self.subTest(text=text):
                self.assertEqual(mask(text), text)

    def test_a_number_that_fails_the_card_check_is_left_alone(self):
        text = "my loyalty number is 1234 5678 9012 3456"
        self.assertEqual(mask(text), text)

    def test_masking_is_stable(self):
        once = mask("4111 1111 1111 1111 and ana@example.com")
        self.assertEqual(mask(once), once)

    ADVERSARIAL = ("1", "a@", "1 ", "1-2 .3a@b")

    @staticmethod
    def _time(text):
        import time
        start = time.perf_counter()
        mask(text)
        return time.perf_counter() - start

    def test_a_long_message_is_fast(self):
        for unit in self.ADVERSARIAL:  # 4,000 characters: far longer than any guest message
            text = unit * (4000 // len(unit))
            self.assertLess(self._time(text), 0.25, unit)

    def test_time_grows_linearly_with_length(self):
        for unit in self.ADVERSARIAL:
            small = min(self._time(unit * 5000) for _ in range(3))
            large = min(self._time(unit * 20000) for _ in range(3))  # 4x the input
            self.assertLess(large, max(small, 1e-4) * 10, unit)        # linear: about 4x, never 16x

    def test_empty_and_plain(self):
        self.assertEqual(mask(""), "")
        self.assertEqual(mask("hello"), "hello")


class WaiterMasksTest(unittest.TestCase):
    """Nothing a guest types reaches the LLM or the disk unmasked."""

    CARD, PHONE, EMAIL = "4111 1111 1111 1111", "+34 612 345 678", "ana@example.com"

    def setUp(self):
        import json
        import tempfile
        from types import SimpleNamespace

        from examples.waiter_brain import Waiter, open_brain
        from examples.waiter_brain.llm import LLMUnderstander

        self.dir = tempfile.mkdtemp(prefix="privacy-")
        self.sent = []

        def create(**req):
            self.sent.append(json.dumps(req))
            out = {"intent": "unknown", "items": [], "allergens": [], "kind": "none", "category": "none",
                   "no_allergies": False, "sentiment": "none"}
            return SimpleNamespace(stop_reason="end_turn",
                                   content=[SimpleNamespace(type="text", text=json.dumps(out))])

        self.waiter = Waiter(open_brain(self.dir, durable=False))
        client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
        self.waiter.nlu = LLMUnderstander(self.waiter.g, client=client)
        self.vid = self.waiter.open_visit(1).visit_id

    def tearDown(self):
        import shutil
        if self.waiter.g.log:
            self.waiter.g.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def disk(self):
        import os
        out = []
        for root, _, files in os.walk(self.dir):
            for f in files:
                with open(os.path.join(root, f), encoding="utf-8") as fh:
                    out.append(fh.read())
        return "".join(out)

    def say_secrets(self):
        self.waiter.handle(self.vid, f"My card is {self.CARD}, call me on {self.PHONE} or {self.EMAIL}")

    def test_the_llm_never_sees_personal_data(self):
        self.say_secrets()
        self.waiter.handle(self.vid, "and what did I just say?")  # the history sent to the LLM is masked too
        self.assertEqual(len(self.sent), 2)
        for secret in (self.CARD, self.PHONE, self.EMAIL):
            self.assertFalse(any(secret in r for r in self.sent), secret)
        self.assertIn("[card]", self.sent[-1])

    def test_the_log_and_snapshot_never_hold_personal_data(self):
        from examples.waiter_brain.store import compact
        self.say_secrets()
        compact(self.waiter.g, self.dir)
        self.say_secrets()
        disk = self.disk()
        for secret in (self.CARD, self.PHONE, self.EMAIL):
            self.assertNotIn(secret, disk)
        self.assertIn("[card]", disk)
        self.assertIn("[email]", disk)

    def test_transcript_shows_the_masked_text(self):
        self.say_secrets()
        said = self.waiter.transcript(self.vid)[1][1]
        self.assertEqual(said, "My card is [card], call me on [phone] or [email]")

    def test_ordinary_ordering_still_works(self):
        from examples.waiter_brain import Graph, Waiter
        w = Waiter(Graph())
        vid = w.open_visit(2).visit_id
        w.handle(vid, "No allergies")
        w.handle(vid, "3 Estrellas please")
        self.assertEqual(w.bill(vid)["lines"][0]["qty"], 3)


if __name__ == "__main__":
    unittest.main()

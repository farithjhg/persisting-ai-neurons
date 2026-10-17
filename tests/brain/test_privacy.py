import unittest

from neurons.privacy import mask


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

    def test_quantities_next_to_a_card_survive(self):
        self.assertEqual(mask("2 4532 2936 1588 2081"), "2 [card]")
        self.assertEqual(mask("4111 1111 1111 1111 2 kites"), "[card] 2 kites")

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
        for text in ("3 kites please", "Two ropes and a lamp", "Shelf 12, the anvil for 2",
                     "The lamp at €6.50 is lovely", "We'd like to collect at 19:30 on 13/10/2026",
                     "1 2 3 4", "12 ropes", "2 x 3 lamps", "€24.00", "total 1,234.56",
                     "from 10:00-22:00", "on 2026-10-13", "on 13.10.2026", "between 2025-2026"):
            with self.subTest(text=text):
                self.assertEqual(mask(text), text)

    def test_a_number_that_fails_the_card_check_is_left_alone(self):
        text = "my loyalty number is 1234 5678 9012 3456"
        self.assertEqual(mask(text), text)

    def test_masking_is_stable(self):
        once = mask("4111 1111 1111 1111 and ana@example.com")
        self.assertEqual(mask(once), once)


if __name__ == "__main__":
    unittest.main()

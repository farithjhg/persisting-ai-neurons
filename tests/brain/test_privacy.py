import unittest

from neurons.privacy import mask


class MaskTest(unittest.TestCase):
    def test_card_numbers_are_masked(self):
        for card in ("4111 1111 1111 1111", "4111-1111-1111-1111", "4111111111111111", "5500 0000 0000 0004",
                     "3782 822463 10005"):
            with self.subTest(card=card):
                self.assertEqual(mask(f"my card is {card}, thanks"), "my card is [card], thanks")

    def test_a_luhn_invalid_number_is_left_alone(self):
        self.assertEqual(mask("reference 4111 1111 1111 1112"), "reference 4111 1111 1111 1112")

    def test_phone_numbers_are_masked(self):
        for phone in ("+34 612 345 678", "612345678", "(020) 7946 0958", "555-0100-123"):
            with self.subTest(phone=phone):
                self.assertEqual(mask(f"call me on {phone} please"), "call me on [phone] please")

    def test_email_addresses_are_masked(self):
        self.assertEqual(mask("send it to jo.bloggs+shop@example.co.uk today"), "send it to [email] today")

    def test_ordinary_numbers_are_left_alone(self):
        for text in ("2 of the 10mm bits", "it costs 12.50", "see you at 18:30", "booked for 2026-10-15",
                     "room 101 on floor 3"):
            with self.subTest(text=text):
                self.assertEqual(mask(text), text)

    def test_everything_in_one_message(self):
        self.assertEqual(mask("card 4111 1111 1111 1111, phone +34 612 345 678, mail a@b.io"),
                         "card [card], phone [phone], mail [email]")


if __name__ == "__main__":
    unittest.main()

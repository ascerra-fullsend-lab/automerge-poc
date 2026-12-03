import unittest

from app.greet import greet


class GreetTest(unittest.TestCase):
    def test_english(self):
        self.assertEqual(greet("Ada"), "Hello, Ada!")

    def test_french(self):
        self.assertEqual(greet("Ada", "fr"), "Bonjour, Ada!")

    def test_unknown_language(self):
        with self.assertRaises(ValueError):
            greet("Ada", "xx")

    def test_empty_name(self):
        with self.assertRaises(ValueError):
            greet("")


if __name__ == "__main__":
    unittest.main()

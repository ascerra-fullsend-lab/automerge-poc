import unittest

from app.farewell import farewell


class FarewellTest(unittest.TestCase):
    def test_english(self):
        self.assertEqual(farewell("Ada"), "Goodbye, Ada!")

    def test_french(self):
        self.assertEqual(farewell("Ada", "fr"), "Au revoir, Ada!")

    def test_empty_name(self):
        with self.assertRaises(ValueError):
            farewell("")


if __name__ == "__main__":
    unittest.main()

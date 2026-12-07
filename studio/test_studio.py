"""Historical test entry point. The regression suite lives in tests/."""
import unittest
from tests.test_studio import StudioTest, triangle


def load_tests(loader, standard_tests, pattern):
    # Discovery collects tests/test_studio.py directly. Explicit legacy invocations still work.
    return standard_tests if pattern is None else unittest.TestSuite()


if __name__ == "__main__":
    unittest.main()

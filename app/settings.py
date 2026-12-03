"""Settings read from the environment."""
import os


def default_language():
    return os.environ.get("GREET_LANGUAGE", "en")

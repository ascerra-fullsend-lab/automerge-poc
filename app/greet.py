"""A tiny module, so the pull requests in this repository have something to change."""

GREETINGS = {
    "en": "Hello",
    "fr": "Bonjour",
}


def greet(name, language="en"):
    """Return a greeting for `name` in `language`."""
    if language not in GREETINGS:
        raise ValueError(f"unknown language: {language}")
    return f"{GREETINGS[language]}, {name}!"

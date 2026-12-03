"""Say goodbye, the same way greet() says hello."""

FAREWELLS = {
    "en": "Goodbye",
    "fr": "Au revoir",
}


def farewell(name, language="en"):
    """Return a farewell for `name` in `language`."""
    if not name:
        raise ValueError("name must not be empty")
    if language not in FAREWELLS:
        raise ValueError(f"unknown language: {language}")
    return f"{FAREWELLS[language]}, {name}!"

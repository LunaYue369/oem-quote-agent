"""Pick the right language version of fixed customer-facing text.

Every text exists in Chinese and English; Chinese gets the Chinese version, any other language the English one.
"""

def resolve(language: str | None) -> str:
    """Which stored version a language actually reads from."""
    if language is None or language == "zh" or language.startswith("zh-"):
        return "zh"
    return "en"


def pick(versions: dict, language: str | None) -> str:
    """Return the version of a text for the given language."""
    return versions[resolve(language)]

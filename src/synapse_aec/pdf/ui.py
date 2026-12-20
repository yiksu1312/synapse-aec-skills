"""Inline the language switcher before inserting any document data."""
from importlib.resources import files


def template(name: str) -> str:
    root = files(__package__)
    html = root.joinpath(name).read_text(encoding="utf-8")
    script = root.joinpath("language.js").read_text(encoding="utf-8")
    return html.replace("__LANGUAGE_JS__", script)

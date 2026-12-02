import json
from pathlib import Path
from .config import ROOT


class Translator:
    def __init__(self, language="zh", directory=None):
        if language not in ("zh", "en"):
            raise ValueError("Language must be zh or en")
        self.language = language
        self.messages = json.loads(((Path(directory) if directory else ROOT / "locales") / (language + ".json")).read_text(encoding="utf-8"))

    def text(self, key, **params):
        return self.messages[key].format(**params)

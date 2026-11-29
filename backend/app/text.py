"""Text normalisation shared by the validator and the Wikipedia parser.

`normalize` makes two strings comparable regardless of case, accents, curly quotes,
dashes, punctuation and whitespace. It is what lets us check "is this evidence quote
really in the plot?" without failing on a curly apostrophe the model straightened.
"""

from __future__ import annotations

import re
import unicodedata

_PUNCT = re.compile(r"[^\w\s]", flags=re.UNICODE)
_WS = re.compile(r"\s+")

# Words too common to count as a "distinctive" title word. "The Dark Knight" -> {dark, knight}.
STOPWORDS = frozenset(
    """a an the of and or in on at to for from with by as is are was be it its this that
    my your his her our their me we you he she they them us i
    de la le el du des di da ki ka ke se hai ho na ek
    part chapter vol volume ii iii iv""".split()
)


def normalize(text: str) -> str:
    """Lowercase, strip accents and punctuation, collapse whitespace."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = _PUNCT.sub(" ", text)
    return _WS.sub(" ", text).strip()


def tokens(text: str) -> list[str]:
    return normalize(text).split()


def stem(word: str) -> str:
    """A deliberately tiny stemmer: enough to make 'idiots' match 'idiot' and
    'gladiators' match 'gladiator' without pulling in a NLP library."""
    for suffix in ("es", "s"):
        if len(word) > 4 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def distinctive_words(title: str) -> set[str]:
    """Title words a clue may never use: not a stopword, at least 3 letters, not a bare number."""
    return {
        w for w in tokens(title) if w not in STOPWORDS and len(w) >= 3 and not w.isdigit()
    }


def word_count(text: str) -> int:
    return len(text.split())


def is_latin(text: str) -> bool:
    """True if the text is (mostly) Latin script. TMDB `original_title` for Hindi films is
    sometimes in Devanagari, which can never appear in an English clue anyway."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    latin = sum(1 for c in letters if "LATIN" in unicodedata.name(c, ""))
    return latin / len(letters) > 0.8

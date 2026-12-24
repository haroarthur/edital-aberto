"""Cut a page into passages that point at its text. The text stays in the page record."""
import re
import unicodedata

LIMIT = 1000
# A change of this id is the only reason to rebuild days already indexed. The daily command refuses a mismatch.
METHOD = 'clause-1000-1'
# A fixed cut of 1,000 characters split two amounts in the earlier measurement. A passage ends at a clause, or
# before a number that would not fit, and never past LIMIT.
CLAUSE = re.compile(r'(?<!\d)[.!?;](?!\d)(?:\s+|$)|\n\s*\n')
NUMBER = re.compile(r'R\$\s*\d{1,3}(?:\.\d{3})+(?:,\d+)?%?|R\$\s*\d+(?:,\d+)?%?|\d{1,3}(?:\.\d{3})+(?:,\d+)?%?|\d+(?:,\d+)?%?')
TOKEN = re.compile(r'[a-z0-9]+')
# Function words are not indexed: their lists are most of a day, and an AND query is carried by the content words.
STOP = frozenset('de da do das dos e a o as os para com que em no na nos nas um uma por se ao ou nao'.split())


def fold(text):
    stripped = unicodedata.normalize('NFD', text.casefold())
    return ''.join(character for character in stripped if unicodedata.category(character) != 'Mn')


def words(text):
    return [word for word in TOKEN.findall(fold(text)) if len(word) >= 2 and word not in STOP]


def cut(text):
    """Slices (start, end) of text, each at most LIMIT characters, pointing at text and not copying it."""
    passages, index, length = [], 0, len(text)
    while index < length:
        while index < length and text[index].isspace():
            index += 1
        if index >= length:
            break
        window_end = min(index + LIMIT, length)
        boundary = CLAUSE.search(text, index, window_end)
        if boundary:
            end = boundary.end()
        elif window_end < length:
            space = text.rfind(' ', index + 1, window_end)
            end = space if space > index else window_end
        else:
            end = window_end
        end = _keep_number_whole(text, index, end)
        while end > index and text[end - 1].isspace():
            end -= 1
        if end <= index:
            end = window_end
        passages.append((index, end))
        index = end
    return passages


def _keep_number_whole(text, start, end):
    look = text[start:min(len(text), start + LIMIT + 32)]
    for match in NUMBER.finditer(look):
        number_start, number_end = start + match.start(), start + match.end()
        if number_start < end < number_end:
            if number_end <= start + LIMIT:
                return number_end
            if number_start > start:
                return number_start
            return min(start + LIMIT, len(text))
    return min(end, start + LIMIT)

"""Cut a page into passages that point at its text. The text stays in the page record."""
import hashlib
import re
import unicodedata
from zoneinfo import ZoneInfo

LIMIT = 1000
# The day of a reading is Brasília's day, for the index and for whoever reads it.
BRASILIA = ZoneInfo('America/Sao_Paulo')
# A change of this id is the only reason to rebuild days already indexed. The daily command refuses a mismatch.
METHOD = 'window-1000-1'
# A fixed cut of 1,000 characters split two amounts in the earlier measurement. The passage ends at the last
# clause end inside the window. A period closes no clause after these abbreviations, the ones that precede a number
# or a name in the public notices, or before a lower-case letter: 'nos termos do art. 75' is one clause.
ABBREVIATIONS = ''.join(rf'(?<!\b(?i:{word}))' for word in ('art', 'arts', 'inc', 'av', 'dr', 'sr', 'n', 'n[º°]'))
CLAUSE = re.compile(rf'(?<!\d)(?:[!?;]|{ABBREVIATIONS}\.(?!\s*[a-zß-öø-ÿ]))(?!\d)(?:\s+|$)|\n\s*\n')
NUMBER = re.compile(r'R\$\s*\d{1,3}(?:\.\d{3})+(?:,\d+)?%?|R\$\s*\d+(?:,\d+)?%?|\d{1,3}(?:\.\d{3})+(?:,\d+)?%?|\d+(?:,\d+)?%?')
TOKEN = re.compile(r'[a-z0-9]+')
# Function words are not indexed: their lists are most of a day, and a content word carries the match.
# This list and the dropped plural "s" are the ones of the measure that chose this search: without the plural rule
# it found about four points less of the needs in the first 20 results.
STOP = frozenset('a o as os de da do das dos em no na nos nas um uma uns umas e ou que se por para com sem ao aos eu meu '
                 'minha me ele ela isso ser ter ja mais mas nao quando qual como so ate pela pelo'.split())

def fold(text):
    stripped = unicodedata.normalize('NFD', text.casefold())
    return ''.join(character for character in stripped if unicodedata.category(character) != 'Mn')


def words(text):
    return [word[:-1] if len(word) > 4 and word.endswith('s') else word
            for word in TOKEN.findall(fold(text)) if len(word) >= 2 and word not in STOP]


def json_lines(text):
    """One JSON value a line. splitlines() also breaks at U+2028 and U+0085, which a page's text may hold raw."""
    return [line for line in text.split('\n') if line.strip()]


def document(url):
    """A file's address as a number, so a word list can drop the readings a later one replaced."""
    return int(hashlib.sha256(url.encode()).hexdigest()[:15], 16)


def prefix(word):
    return word[:2]


def suffix(control):
    """The last two digits of the CNPJ, which is how the tender tables are already split."""
    return control[12:14] if len(control) >= 14 and control[12:14].isdigit() else 'xx'


def cut(text):
    """Slices (start, end) of text, each at most LIMIT characters, pointing at text and not copying it."""
    passages, index, length = [], 0, len(text)
    while index < length:
        while index < length and text[index].isspace():
            index += 1
        if index >= length:
            break
        window_end = min(index + LIMIT, length)
        # The rest of a page that fits stays together: a clause rule would leave its last amount on its own.
        end = window_end
        if window_end < length:
            ends = [match.end() for match in CLAUSE.finditer(text, index, window_end)]
            if ends:
                end = ends[-1]
            else:
                # A line break first: a table row keeps its item beside its price.
                for separator in '\n ':
                    found = text.rfind(separator, index + 1, window_end)
                    if found > index:
                        end = found
                        break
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

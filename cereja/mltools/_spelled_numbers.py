"""Brazilian Portuguese numbers in words, and the value of numbers written in words.

The public functions are ``convert_number_to_spelled`` and
``convert_spelled_to_number``, in ``cereja.mltools.preprocess``.
"""

from datetime import datetime
import re
from typing import Callable, Iterable, Match, Pattern, Tuple

from ..config import NUMBER_WORDS

_THOUSAND = 1000
_MILLION = 1000 ** 2

# The first spelling of each value is the one that is written; the others are only read.
_WORDS = {}
for _word, _value in NUMBER_WORDS['pt'].items():
    _WORDS.setdefault(_value, _word)
_HUNDRED_AND = 'cento'
_FEMININE_UNITS = {1: 'uma', 2: 'duas'}

# Each scale is a thousand times the next one, so a longer number is read digit by digit.
_SCALES = (('trilhão', 'trilhões'), ('bilhão', 'bilhões'), ('milhão', 'milhões'), ('mil', 'mil'), ('', ''))
_MAX_DIGITS = 3 * len(_SCALES)

_ORDINAL_UNITS = 'primeiro segundo terceiro quarto quinto sexto sétimo oitavo nono'.split()
_ORDINAL_TENS = ('décimo vigésimo trigésimo quadragésimo quinquagésimo sexagésimo septuagésimo octogésimo '
                 'nonagésimo').split()
_ORDINAL_HUNDREDS = ('centésimo ducentésimo trecentésimo quadringentésimo quingentésimo sexcentésimo '
                     'septingentésimo octingentésimo nongentésimo').split()
_FRACTIONS = {2: 'meio', 3: 'terço', 4: 'quarto', 5: 'quinto'}

_MONTHS = 'janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro'.split()
_CURRENCIES = {
    'R$':  ('real', 'reais', 'centavo', 'centavos'),
    'US$': ('dólar', 'dólares', 'centavo', 'centavos'),
    '€':   ('euro', 'euros', 'centavo', 'centavos'),
}
_DEGREES = {'C': ' Celsius', 'F': ' Fahrenheit'}

# The gender of a number follows the noun that is counted. The end of the noun
# decides it for most of them, and these sets hold the common exceptions.
_FEMININE_ENDINGS = ('a', 'ção', 'são', 'dade', 'tude', 'agem')
_FEMININE_NOUNS = frozenset(
    'árvore base chave classe colher cor crise equipe fase flor frase gente gravidez hipótese irmã lei luz maçã '
    'manhã mãe mão mulher noite nuvem opinião ordem origem parte rede região religião reunião razão questão sede '
    'série tarde tese torre união vez voz'.split())
_MASCULINE_ENDINGS = ('ista', 'ema', 'grama', 'coração')
_FEMININE_DESPITE_ENDING = frozenset('algema conquista entrevista gema lista pista revista vista'.split())
_MASCULINE_NOUNS = frozenset(
    'aroma astronauta atleta axioma camarada clima colega cometa dálmata dia diploma drama fantasma gorila guarda '
    'idioma mapa panda panorama personagem pijama planeta poeta profeta sintoma trauma'.split())
# Words that end as a feminine noun and follow a number without being counted, without the final "s".
_NOT_NOUNS = frozenset(
    'a acima agora ainda apena aquela cada contra da ela embora era essa esta fora ma minha na nada para pela pra '
    'são sua toda uma'.split())
# In "capítulo 1 trata", the number names the chapter instead of counting what follows.
_NUMBERED = frozenset(
    'anexo artigo aula bloco canal capítulo coluna dia episódio etapa fase figura grupo item linha lote nível nota '
    'número opção página parte passo questão sala seção tabela temporada tipo tópico turma versão volume'.split())

_WHOLE = rf'\d{{1,3}}(?:\.\d{{3}}){{1,{len(_SCALES) - 1}}}(?![.\d])|\d+'
_START, _END = r'(?<![\w.,/])', r'(?![\d/])'
# A day and a month that can hardly be a fraction: 05/01, 25/12.
_DAY_AND_MONTH = r'(?=\d\d/0[1-9]|(?:1[3-9]|2\d|3[01])/1[0-2])'
# How many characters around a number are looked at to choose its gender.
_CONTEXT = 64
_SCALE_WORDS = '|'.join(name for names in _SCALES for name in dict.fromkeys(names) if name)
_TAG = re.compile(r'(\[[^\[\]]*\])')
_FEMININE_BEFORE = re.compile(r'\b(?:à|às|as|das|nas|pelas|essas|estas|aquelas|outras|suas|minhas)\s+$', re.IGNORECASE)
_LAST_WORD = re.compile(r'([^\W\d_]+)\s+$')
# In "2 ou 3 mil pessoas", both numbers count people.
_COUNTED = re.compile(r'(?P<more>\s+(?:ou|a)\s+\d+)?(?P<thousands>\s+mil)?\s+(?P<noun>[^\W\d_]+)', re.IGNORECASE)
_NOUN_AFTER = re.compile(r'\s+(?!(?:a|as|até|com|de|do|dos|da|das|e|em|já|na|no|não|o|os|ou|para|por|que|são)\b)'
                         r'[^\W\d_]', re.IGNORECASE)


def spelled_value(values: Iterable[int]) -> int:
    """
    Value of a number written in words, given the value of each word.

    >>> spelled_value([2, 1000, 300, 40, 5])
    2345
    """
    total = group = 0
    for value in values:
        if value >= _THOUSAND:
            total += (group or 1) * value
            group = 0
        elif value == 100 and group:  # "two hundred"
            group *= value
        else:
            group += value
    return total + group


def spell_numbers(text: str) -> str:
    """Replace the numbers of a text by words, except inside square brackets."""
    pieces = _TAG.split(text)
    return ''.join(piece if index % 2 else _spell(piece) for index, piece in enumerate(pieces))


def _spell(text: str) -> str:
    for pattern, replace in _RULES:
        text = pattern.sub(replace, text)
    return text


def _cardinal(value: int, feminine: bool = False) -> str:
    """The number in words, up to the hundreds of trillions."""
    if value == 0:
        return 'zero'
    parts = []
    group = 0
    for position, (singular, plural) in enumerate(_SCALES):
        current = value // _THOUSAND ** (len(_SCALES) - 1 - position) % _THOUSAND
        if not current:
            continue
        group = current
        if singular == 'mil' and group == 1:
            parts.append(singular)
            continue
        # Millions are always masculine; thousands and units follow the noun.
        words = _hundreds(group, feminine and singular in ('mil', ''))
        parts.append(f'{words} {singular if group == 1 else plural}'.strip())
    if len(parts) > 1 and (group < 100 or group % 100 == 0):
        parts.insert(-1, 'e')
    return ' '.join(parts)


def _hundreds(value: int, feminine: bool) -> str:
    """A number from 1 to 999."""
    if value == 100:
        return _WORDS[value]
    words = []
    hundreds, rest = value // 100 * 100, value % 100
    if hundreds:
        word = _HUNDRED_AND if hundreds == 100 else _WORDS[hundreds]
        words.append(word[:-2] + 'as' if feminine and hundreds > 100 else word)
    if rest > 20:
        words.append(_WORDS[rest // 10 * 10])
        rest %= 10
    if rest:
        words.append(_FEMININE_UNITS.get(rest, _WORDS[rest]) if feminine else _WORDS[rest])
    return ' e '.join(words)


def _ordinal(value: int, feminine: bool) -> str:
    """An ordinal from 1 to 999."""
    names = (_ORDINAL_HUNDREDS, value // 100), (_ORDINAL_TENS, value // 10 % 10), (_ORDINAL_UNITS, value % 10)
    words = [words[digit - 1] for words, digit in names if digit]
    return ' '.join(word[:-1] + 'a' if feminine else word for word in words)


def _digits(text: str) -> str:
    return ' '.join('zero' if digit == '0' else _WORDS[int(digit)] for digit in text if digit.isdigit())


def _integer(written: str) -> int:
    return int(written.replace('.', ''))


def _whole(written: str, feminine: bool = False) -> str:
    """A whole number as it is written. A zero at the start means a code, such as 007."""
    if len(written) > 1 and written[0] == '0':
        return _digits(written)
    return _cardinal(_integer(written), feminine)


def _decimals(digits: str) -> str:
    """What follows the comma: the zeros one by one, then the rest as a number if it is short."""
    rest = digits.lstrip('0')
    if len(digits) > 3 or not rest:
        return _digits(digits)
    return ' '.join(['zero'] * (len(digits) - len(rest)) + [_cardinal(int(rest))])


def _is_feminine_noun(word: str) -> bool:
    if word in _MASCULINE_NOUNS or word in _NOT_NOUNS:
        return False
    if word in _FEMININE_NOUNS or word in _FEMININE_DESPITE_ENDING:
        return True
    return word.endswith(_FEMININE_ENDINGS) and not word.endswith(_MASCULINE_ENDINGS)


def _singulars(word: str) -> Tuple[str, ...]:
    """The possible singular forms of a plural noun, or nothing if the word is not a plural."""
    if word.endswith('ões'):
        return (word[:-3] + 'ão',)
    if word.endswith('ns'):
        return (word[:-2] + 'm',)
    if word.endswith('es'):
        return word[:-1], word[:-2]
    return (word[:-1],) if word.endswith('s') else ()


def _is_feminine(value: int, before: str, after: str) -> bool:
    """Whether the number counts something feminine, by the words around it."""
    if _FEMININE_BEFORE.search(before):
        return True
    counted = _COUNTED.match(after)
    if not counted:
        return False
    noun = counted['noun'].lower()
    if value == 1 and counted['thousands']:
        return False
    if value > 1 or counted['more']:
        # Only a plural can be counted here, which leaves out the verb of "versão 2 começa".
        return any(_is_feminine_noun(singular) for singular in _singulars(noun))
    previous = _LAST_WORD.search(before)
    return _is_feminine_noun(noun) and not (previous and previous[1].lower() in _NUMBERED)


def _around(match: Match) -> Tuple[str, str]:
    start, end = match.span()
    return match.string[max(0, start - _CONTEXT):start], match.string[end:end + _CONTEXT]


def _money(match: Match) -> str:
    minus = 'menos ' if match['minus'] or match['inner_minus'] else ''
    one, many, cent, cents = _CURRENCIES[match['symbol']]
    whole, decimals, scale = match['whole'], match['decimals'], match['scale']
    if scale or len(decimals or '') > 2:
        said = _whole(whole) + (f' vírgula {_decimals(decimals)}' if decimals else '')
        if scale:
            said += f' {scale}' if scale == 'mil' else f' {scale} de'
        return f'{minus}{said} {many}'
    value, change = _integer(whole), int((decimals or '0').ljust(2, '0'))
    said = []
    if value or not change:
        link = ' de ' if value and value % _MILLION == 0 else ' '
        said.append(f'{_cardinal(value)}{link}{one if value == 1 else many}')
    if change:
        said.append(f'{_cardinal(change)} {cent if change == 1 else cents}')
    return minus + ' e '.join(said)


def _date(match: Match) -> str:
    fields = match.groupdict()
    day, month, year = fields['day'], fields['month'], fields.get('year')
    # The rule without a year must accept 29/02.
    year_format = '%y' if year and len(year) == 2 else '%Y'
    try:
        date = datetime.strptime(f'{day}/{month}/{year or 2000}', f'%d/%m/{year_format}')
    except ValueError:
        return match[0]
    said = f"{'primeiro' if date.day == 1 else _cardinal(date.day)} de {_MONTHS[date.month - 1]}"
    return f'{said} de {_cardinal(date.year)}' if year else said


def _time(match: Match) -> str:
    hours, minutes = int(match[1]), int(match[2] or 0)
    said = f"{_cardinal(hours, feminine=True)} {'hora' if hours < 2 else 'horas'}"
    return f'{said} e {_cardinal(minutes)}' if minutes else said


def _degrees(match: Match) -> str:
    return f"{match[1]} {'grau' if match[1] == '1' else 'graus'}{_DEGREES.get(match[2], '')}"


def _code(match: Match) -> str:
    """Phone numbers, postal codes, CPF and CNPJ, with a pause at each separator."""
    return ', '.join(_digits(part) for part in re.split(r'\D+', match[0]))


def _range(match: Match) -> str:
    first, last, percent = match.groups()
    before, after = _around(match)
    feminine = not percent and _is_feminine(max(int(last), 2), before, after)
    said = f'{_whole(first, feminine)} a {_whole(last, feminine)}'
    return f'{said} por cento' if percent else said


def _slash(match: Match) -> str:
    """A small fraction, such as 1/2 or 3/4, or two numbers with a slash between them."""
    first, last = match.groups()
    upper, lower = int(first), int(last)
    if not 0 < upper < lower or lower not in _FRACTIONS:
        return f'{_whole(first)} barra {_whole(last)}'
    if lower == 2:
        return 'meia' if _is_feminine(1, *_around(match)) else 'meio'
    return f"{_cardinal(upper)} {_FRACTIONS[lower]}{'' if upper == 1 else 's'}"


def _times(match: Match) -> str:
    value = int(match[1])
    return f"{_cardinal(value, feminine=True)} {'vez' if value == 1 else 'vezes'}"


def _number(match: Match) -> str:
    whole, decimals, points = match['whole'], match['decimals'], match['points']
    before, after = _around(match)
    if decimals:
        said = f'{_whole(whole)} vírgula {_decimals(decimals)}'
    elif points:
        parts = points.split('.')[1:]
        said = ' ponto '.join([_whole(whole)] + [_digits(part) if len(part) > 3 else _whole(part) for part in parts])
    elif match['percent']:
        said = _whole(whole)
    else:
        value = _integer(whole)
        said = _whole(whole, _is_feminine(value, before, after))
        if value and value % _MILLION == 0 and _NOUN_AFTER.match(after):
            said += ' de'
    if match['percent']:
        said += ' por cento'
    # Keeps "10km" from becoming a single word.
    glued = ' ' if after[:1].isalpha() else ''
    return f"{'menos ' if match['minus'] else ''}{said}{glued}"


def _rule(pattern: str, replace: Callable[[Match], str]) -> Tuple[Pattern, Callable[[Match], str]]:
    return re.compile(pattern), replace


# The order matters: numbers with a form of their own come before the plain ones.
_RULES = (
    _rule(rf'(?<![^\W_])(?<!\d[.,])\d{{{_MAX_DIGITS + 1},}}', lambda match: _digits(match[0])),
    _rule(rf'(?:(?<!\S)(?P<minus>-))?(?P<symbol>US\$|R\$|€)\s?(?P<inner_minus>-)?(?P<whole>{_WHOLE})'
          rf'(?:[.,](?P<decimals>\d+))?(?:\s+(?P<scale>{_SCALE_WORDS})\b)?', _money),
    _rule(rf'{_START}(?P<day>\d{{1,2}})/(?P<month>\d{{1,2}})/(?P<year>\d{{4}}|\d{{2}}){_END}', _date),
    _rule(rf'{_START}(?P<year>\d{{4}})-(?P<month>\d{{2}})-(?P<day>\d{{2}})(?![\d-])', _date),
    _rule(rf'(?:(?<=\bdia )|(?<=\baté )|(?<=\bdesde ))(?P<day>\d{{1,2}})/(?P<month>\d{{1,2}}){_END}', _date),
    _rule(rf'{_START}{_DAY_AND_MONTH}(?P<day>\d\d)/(?P<month>\d\d){_END}', _date),
    _rule(r'\b(?:\d{3}\.\d{3}\.\d{3}|\d{2}\.\d{3}\.\d{3}/\d{4})-\d{2}\b', _code),
    _rule(rf'{_START}([01]?\d|2[0-3])(?:\s?h|:(?=\d\d))([0-5]\d)?(?:min)?(?![\w:])', _time),
    _rule(r'(?<!\d)(\d+(?:,\d+)?)\s?[°º]\s?([CF])\b', _degrees),
    _rule(r'(?<!\d)(\d+(?:,\d+)?)\s?(°)', _degrees),
    _rule(rf'{_START}(?!20\d\d-20)(?:(?:[2-9]\d{{3}}|9\d{{4}})-\d{{4}}|\d{{5}}-\d{{3}})(?![\w-]|[.,]\d)', _code),
    _rule(rf'{_START}(?<!\d-)(\d+)\s?[-–]\s?(\d+)(?![\w-]|[.,]\d)(?:\s?(%))?', _range),
    _rule(r'\b([1-9]\d{0,2})\.?([ºª])', lambda match: _ordinal(int(match[1]), match[2] == 'ª')),
    _rule(rf'{_START}(\d+)/(\d+)(?![\w/]|[.,]\d)', _slash),
    _rule(rf'{_START}(?<!:)(\d+)(?:\s?[x×]\s?|:)(\d+)(?![\w:])',
          lambda match: f'{_whole(match[1])} por {_whole(match[2])}'),
    _rule(rf'{_START}(\d+)x\b', _times),
    _rule(rf'(?<![^\W_])(?:(?<!\S)(?P<minus>-))?(?P<whole>{_WHOLE})'
          r'(?:,(?P<decimals>\d+)|(?P<points>(?:\.\d+)+))?(?![\dºª])(?:\s?(?P<percent>%))?', _number),
)

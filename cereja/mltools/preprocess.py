"""

Copyright (c) 2019 The Cereja Project

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

from decimal import Decimal
import re
from typing import AnyStr, Sequence, Union, List, Tuple
from unicodedata import normalize as _normalize

from ..config import (
    ENG_CONTRACTIONS,
    PUNCTUATION,
    VALID_LANGUAGE_CHAR,
    LANGUAGES,
    STOP_WORDS,
    NUMBER_WORDS
)
from ._spelled_numbers import spell_numbers, spelled_value

_NORMALIZE_VALUES = "".join(PUNCTUATION)


def split_by_punct(text: str, punct: str = '.!?') -> list:
    """
    split text by periods.

    :param text: any string
    :param punct: string of chars
    :return:
    """
    if not isinstance(punct, str):
        raise TypeError('Send punct send the strings in string format: "!.?"')
    # Regular expression to split text by periods
    pattern = r'(?<=[%s])\s+' % punct
    texts = re.split(pattern, text)
    return texts


def convert_number_to_spelled(text: Union[str, int, float, Decimal], lang: str = 'pt') -> str:
    """
    Write the numbers of a text in full, as they are said in Brazilian Portuguese.

    It covers whole numbers, decimals, money (R$, US$ and €), percentages, times, dates, ordinals, ranges, small
    fractions, phone numbers and codes. The number follows the gender of the noun that it counts, which is
    guessed by the end of the word. Text inside square brackets, such as the tag "[laughter]", is not changed.

    >>> convert_number_to_spelled('Custa R$ 2.345,50.')
    'Custa dois mil trezentos e quarenta e cinco reais e cinquenta centavos.'
    >>> convert_number_to_spelled('Às 14h30 de 25/12/2026')
    'Às catorze horas e trinta de vinte e cinco de dezembro de dois mil e vinte e seis'
    >>> convert_number_to_spelled(-7.5)
    'menos sete vírgula cinco'

    :param text: any text, or a number
    :param lang: only "pt" is supported
    :return: the text without digits, except the ones inside a word (MP3) or square brackets
    """
    if lang.lower() != 'pt':
        raise ValueError("Unsupported language")
    if isinstance(text, (int, float, Decimal)):
        text = format(Decimal(str(text)), 'f').replace('.', ',')
    if not isinstance(text, str):
        raise TypeError(f"{type(text)} is not acceptable. Only str, int, float and Decimal types.")
    return spell_numbers(text)


def convert_spelled_to_number(text, lang='pt'):
    words = NUMBER_WORDS.get(lang.lower())
    if words is None:
        raise ValueError("Unsupported language")

    text = text.replace(',', '')
    text = text.replace(' e ', ' ')
    text = text.replace('-', ' ')

    parts = text.split()
    result = []
    values = []
    for word in parts:
        if word in words:
            values.append(words[word])
            continue
        if values and word == 'uma':  # alone it is usually an article, as in "uma casa"
            values.append(1)
            continue
        if values:
            result.append(str(spelled_value(values)))
            values = []
        result.append(word)
    if values:
        result.append(str(spelled_value(values)))
    return ' '.join(result)


def remove_delimited_text(text, delimiters: Sequence[Tuple[AnyStr, AnyStr]] = (("*", '*'), ("(", ")"), ("[", "]"))):
    """
    Remove words or phrases delimited by bullets from the provided text.

    Arguments:
      text(str): The text to be processed.
      delimiters (Sequence[Tuple[AnyStr, AnyStr]], optional): A sequence of tuples that specify the start and end markers of the delimited words or phrases.
          The default is (("*", '*'), ("(", ")"), ("[", "]")).

    Returns:
      str: The rendered text, without the delimited words or phrases.

    Example:
      >>> text = "Hello world of *options*! [shows options] How are you (walks out and says)?"
      >>> clear_text = remove_delimited_text(text)
      >>> print(clear_text)
      "Hello world! How are you?"
    """
    pattern = '|'.join(f'({re.escape(start)}{r".*?"}{re.escape(end)})' for start, end in delimiters)
    text = re.sub(pattern, "", text)
    return text


def separate(
        text: AnyStr, sep: Union[AnyStr, Sequence[AnyStr]] = PUNCTUATION, between_char=False
) -> str:
    """
    Creating a space between an element in sep values
    PUNCTUATION = {'?', '!', ',', '.'}
    e.g:

    >>> separate('how are you?', sep='?')
    'how are you ?'
    >>> separate('how are you,man?', sep=('?',','), between_char=True)
    'how are you , man ?'

    :param text: Any text
    :param sep: values that will be separated. Accepted types (str, list and tuple)
    :param between_char: if True the sep values that's on between chars it will be separated.
                         eg. "it's" -> "it ' s"
    :return: processed text
    """
    if isinstance(sep, str):
        sep = (sep,)
    if not isinstance(sep, (tuple, list)):
        raise TypeError(f"{type(sep)} is not acceptable. Only (str, list and tuple) types")
    if not isinstance(text, str):
        raise TypeError(f"{type(text)} is not acceptable. Only str type.")
    new_text = []
    for word in text.split():
        for i in sep:
            if (word.startswith(i) or word.endswith(i)) or between_char is True:
                word = f" {i} ".join(word.split(i)).strip()
        new_text += word.split()
    return " ".join(new_text)


def accent_remove(text: AnyStr) -> AnyStr:
    return _normalize("NFD", text).encode("ascii", "ignore").decode("UTF-8")


def replace_english_contractions(sentence: AnyStr) -> str:
    """
    Returns phrase without contractions
    """
    replaced_sentence = []
    for word in sentence.split(" "):
        if word.lower() in ENG_CONTRACTIONS:
            # Todo: create function that chooses the appropriate value
            word = ENG_CONTRACTIONS.get(word.lower()).split(",")[0]
        replaced_sentence.append(word)
    return " ".join(replaced_sentence)


def remove_extra_chars(sentence: str) -> str:
    """
    Replaces unnecessary blanks and punctuation
    analyzed values -> ['?', '!', ',', '.', ' ']
    e.g
        'i   like it!!!' --> 'i like it!'
    """
    sentence = re.sub(f"([{_NORMALIZE_VALUES}])+", r"\1", sentence)
    return re.sub("[\t\n\r\x0b\x0c ]+", " ", sentence).strip()


def remove_non_language_elements(sentence: str) -> str:
    for invalid in set(sentence).difference(VALID_LANGUAGE_CHAR):
        sentence = sentence.replace(invalid, "")
    return sentence.strip()


def remove_punctuation(sentence: str, punctuation: str = None):
    """
    Default Punctuation -> [',', '!', '#', '$', '%', "'", '*', '+', '-', '.', '/', '?', '@', '\\', '^', '_', '~']
    """
    punctuation = punctuation or "".join(PUNCTUATION)
    for x in punctuation:
        sentence = sentence.replace(x, "")
    return sentence.strip()


def remove_stop_words(
        sentence: str, stop_words: List[str] = None, language: str = "english"
):
    """
    Default Stop Words -> ['is', 'are', 'am', 'at', 'a', 'an', 'of', 'the']
    """
    language = language.lower()
    if language not in LANGUAGES:
        print(f'Language "{language}" not found. Available languages: {LANGUAGES}')

    stop_words = stop_words if stop_words else STOP_WORDS.get(language, None)
    sentence = (
        " ".join([word for word in sentence.split() if word.lower() not in stop_words])
        if stop_words
        else sentence
    )
    return sentence.strip()


def preprocess(
        text: str,
        is_destructive: bool = False,
        is_lower: bool = None,
        is_remove_accent: bool = None,
        is_remove_punctuation: bool = None,
):
    """
    Run pack of preprocess functions

    non-destructive functions: remove_extra_chars, remove_non_language_elements and separate
    destructive functions: lower, accent_remove and remove_punctuation

    @param text: any string data.
    @param is_destructive: is a bool value, if True exec non-destructive and destructive functions
    @param is_lower: bool
    @param is_remove_accent: bool
    @param is_remove_punctuation: bool
    @return: preprocessed text
    """
    if is_destructive or is_lower:
        text = text.lower()
    text = remove_extra_chars(text)
    text = remove_non_language_elements(text)
    if is_destructive or is_remove_accent:
        text = accent_remove(text)

    if is_destructive or is_remove_punctuation:
        text = remove_punctuation(text)
    else:
        text = separate(text)
    return text

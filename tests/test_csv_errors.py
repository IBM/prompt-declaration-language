"""`parser: csv` on a quoted field that is never closed.

`csv.reader` reads such a field to the end of the output and returns it, with
every line after the quote inside it. That parse is now an error. Every other
output parses as it did, including the shapes a strict reader would reject.
"""

import csv
import random
from io import StringIO

import pytest

from pdl.pdl import exec_dict, exec_str
from pdl.pdl_ast import PDLRuntimeError
from pdl.pdl_interpreter import _csv_unclosed_quote
from pdl.pdl_location_utils import located_message


def run_error(prog: str) -> str:
    with pytest.raises(PDLRuntimeError) as exc:
        exec_str(prog)
    assert exc.value.loc is not None
    return located_message(exc.value.loc, exc.value.message)


def unclosed(text: str):
    return _csv_unclosed_quote(text, list(csv.reader(StringIO(text))))


def test_an_unclosed_quote_is_reported_where_it_opens():
    prog = 'text: "a,b\\nc,\\"open\\nd,e\\n"\nparser: csv\n'
    assert run_error(prog) == (
        "<program>:2:1 - `parser: csv` found a quoted field that is never closed"
        "\n  in parser"
        "\n"
        '\noutput:2 | c,"open'
        "\n         |   ^ this quote is never closed"
        "\n"
        '\n  help: add the closing `"`, or remove the opening one.'
    )


@pytest.mark.parametrize(
    "text, expected",
    [
        # A quoted field over several lines is closed.
        ('a,"multi\nline",b\nc,d\n', [["a", "multi\nline", "b"], ["c", "d"]]),
        # Text after a closing quote is kept, as it was.
        ('1,"Ada" Lovelace\n2,"Grace" \n', [["1", "Ada Lovelace"], ["2", "Grace "]]),
        # A quote inside an unquoted field is a character.
        ('a,b"c\n', [["a", 'b"c']]),
        ('x,"ok"', [["x", "ok"]]),
        ("plain,text\n", [["plain", "text"]]),
    ],
)
def test_other_outputs_parse_as_before(text, expected):
    assert exec_dict({"data": text, "parser": "csv"}) == expected


@pytest.mark.parametrize(
    "text, position",
    [
        ('a,"', (1, 3)),
        ('"open\nx,y\n', (1, 1)),
        ('a,"x""y\n', (1, 3)),
        ('"a"\r\n"b\r\nc\r\n', (2, 1)),
        # An earlier closed quote with text after it does not hide a later one.
        ('1,"Ada" x\n2,"open\n3,z\n', (2, 3)),
    ],
)
def test_the_opening_quote_is_found(text, position):
    assert unclosed(text) == position


def test_the_detector_agrees_with_the_strict_reader():
    """`strict=True` reports a text that ends inside a quoted field as
    `unexpected end of data`, when it gets that far."""
    rng = random.Random(0)
    alphabet = ["a", ",", '"', '"', "\n", "\r\n", " "]
    for _ in range(5000):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 10)))
        try:
            list(csv.reader(StringIO(text), strict=True))
            truth = False
        except csv.Error as exc:
            if "unexpected end of data" not in str(exc):
                continue
            truth = True
        found = unclosed(text)
        assert (found is not None) == truth, text
        if found is not None:
            line, col = found
            assert line is not None and col is not None
            assert text.split("\n")[line - 1][col - 1] == '"', text

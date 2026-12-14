from pytest import CaptureFixture

from pdl.pdl_interpreter import empty_scope, generate


def do_test(t, capsys):
    generate(t["file"], None, empty_scope, None)
    captured = capsys.readouterr()
    output_string = captured.out + "\n" + captured.err
    output = output_string.split("\n")
    print(output)
    assert set(output) == set(t["errors"])


# `{description, texts}` names no kind of block. Before the analyzer used the
# block discriminator, `description` (shared by every block) made the function
# block win a field count, and this program was told it lacked `function:` and
# `return:`.
line = {
    "file": "tests/data/line/hello.pdl",
    "errors": [
        "",
        "tests/data/line/hello.pdl:2:1 - this is not a PDL block: nothing here "
        "says what it does",
        "2 | texts:",
        "  | ^ `texts` does not name a block kind",
        "  Every block is named by the one field that says what it does. This mapping",
        "  has none of them: `model`, `code`, `text`, `data`, `call`, `if`, `repeat`,",
        "  `read`, `get`, `function`, `include`, `import`, `array`, `object`, `lastOf`,",
        "  `sequence`, `match`, `map`, `content`, `args`, `factor`, `aggregator`,",
        "  `platform` or `processor`.",
        "  help: did you mean `text:` instead of `texts:`?",
    ],
}


def test_line(capsys: CaptureFixture[str]):
    do_test(line, capsys)


line1 = {
    "file": "tests/data/line/hello1.pdl",
    "errors": [
        "",
        "tests/data/line/hello1.pdl:7:7 - Field not allowed: num_iterations",
        "  in text[2].num_iterations",
        # The candidates are the fields of the block the key is written on.
        "  help: did you mean `maxIterations:` instead of `num_iterations:`?",
    ],
}


def test_line1(capsys: CaptureFixture[str]):
    do_test(line1, capsys)


line3 = {
    "file": "tests/data/line/hello3.pdl",
    "errors": [
        "",
        "tests/data/line/hello3.pdl:7:3 - Type errors during spec checking:",
        "  in text[1].spec",
        "tests/data/line/hello3.pdl:7:3 -  World! should be of type <class 'int'>",
    ],
}


def test_line3(capsys: CaptureFixture[str]):
    do_test(line3, capsys)


line4 = {
    "file": "tests/data/line/hello4.pdl",
    "errors": [
        "",
        "tests/data/line/hello4.pdl:5:7 - this is not a PDL block: nothing here "
        "says what it does",
        "  in text[2]",
        "5 |     - repeats:",
        "  |       ^ `repeats` does not name a block kind",
        "...",
        "7 |       maxIterations: 3",
        "  |       ^ `maxIterations` does not name a block kind",
        "  Every block is named by the one field that says what it does. This mapping",
        "  has none of them: `model`, `code`, `text`, `data`, `call`, `if`, `repeat`,",
        "  `read`, `get`, `function`, `include`, `import`, `array`, `object`, `lastOf`,",
        "  `sequence`, `match`, `map`, `content`, `args`, `factor`, `aggregator`,",
        "  `platform` or `processor`.",
        "  note: `repeats` is not a field any block accepts.",
        "  note: `maxIterations` is a field of `repeat` or `map` blocks, so the block",
        "        kind is what is missing.",
        "  help: did you mean `repeat:` instead of `repeats:`?",
    ],
}


def test_line4(capsys: CaptureFixture[str]):
    do_test(line4, capsys)


line7 = {
    "file": "tests/data/line/hello7.pdl",
    "errors": [
        "",
        "tests/data/line/hello7.pdl:4:3 - Field not allowed: lans",
        "  in text[1].lans",
        "  help: did you mean `lang:` instead of `lans:`?",
    ],
}


def test_line7(capsys: CaptureFixture[str]):
    do_test(line7, capsys)


line8 = {
    "file": "tests/data/line/hello8.pdl",
    "errors": [
        "",
        # `lang:` alone does not make a code block -- `code:` does -- so
        # neither key of this item names a kind.
        "tests/data/line/hello8.pdl:4:3 - this is not a PDL block: nothing here "
        "says what it does",
        "  in text[1]",
        "4 | - lang: python",
        "  |   ^ `lang` does not name a block kind",
        "5 |   codea: |",
        "  |   ^ `codea` does not name a block kind",
        "  Every block is named by the one field that says what it does. This mapping",
        "  has none of them: `model`, `code`, `text`, `data`, `call`, `if`, `repeat`,",
        "  `read`, `get`, `function`, `include`, `import`, `array`, `object`, `lastOf`,",
        "  `sequence`, `match`, `map`, `content`, `args`, `factor`, `aggregator`,",
        "  `platform` or `processor`.",
        "  note: `codea` is not a field any block accepts.",
        "  note: `lang` is a field of `code` blocks, so the block kind is what is",
        "        missing.",
        "  help: did you mean `code:` instead of `codea:`?",
    ],
}


def test_line8(capsys: CaptureFixture[str]):
    do_test(line8, capsys)


line9 = {
    "file": "tests/data/line/hello9.pdl",
    "errors": [
        "",
        "tests/data/line/hello9.pdl:4:3 - Type errors during spec checking:",
        "  in text[0].spec",
        "tests/data/line/hello9.pdl:4:3 - hello should be of type <class 'int'>",
    ],
}


def test_line9(capsys: CaptureFixture[str]):
    do_test(line9, capsys)


line10 = {
    "file": "tests/data/line/hello10.pdl",
    "errors": [
        "",
        "tests/data/line/hello10.pdl:7:3 - QUESTION should be an object",
        "  in text[1].defs",
    ],
}


def test_line10(capsys: CaptureFixture[str]):
    do_test(line10, capsys)


line11 = {
    "file": "tests/data/line/hello11.pdl",
    "errors": [
        "",
        "tests/data/line/hello11.pdl:7:3 - Field not allowed: defss",
        "  in text[1].defss",
        "  help: did you mean `defs:` instead of `defss:`?",
    ],
}


def test_line11(capsys: CaptureFixture[str]):
    do_test(line11, capsys)


line12 = {
    "file": "tests/data/line/hello12.pdl",
    "errors": [
        "",
        "tests/data/line/hello12.pdl:11:3 - Type errors during spec checking:",
        "  in text[2].spec",
        "tests/data/line/hello12.pdl:11:3 - How are you? should be of type <class 'bool'>",
    ],
}


def test_line12(capsys: CaptureFixture[str]):
    do_test(line12, capsys)


line13 = {
    "file": "tests/data/line/hello13.pdl",
    "errors": [
        "",
        "tests/data/line/hello13.pdl:12:7 - Type errors during spec checking:",
        "  in text[2].repeat.text[0].spec",
        "tests/data/line/hello13.pdl:12:7 - 1 should be of type <class 'str'>",
    ],
}


def test_line13(capsys: CaptureFixture[str]):
    do_test(line13, capsys)


line14 = {
    "file": "tests/data/line/hello14.pdl",
    "errors": [
        "",
        "tests/data/line/hello14.pdl:16:3 - Type errors in result of the function translate:",
        "  in text[2].return",
        "tests/data/line/hello14.pdl:16:3 - Bonjour le monde! should be of type <class 'int'>",
    ],
}


def test_line14(capsys: CaptureFixture[str]):
    do_test(line14, capsys)


line15 = {
    "file": "tests/data/line/hello15.pdl",
    "errors": [
        "",
        "tests/data/line/hello15.pdl:7:7 - Error during the evaluation of ${ boolean }: 'boolean' is undefined",
        "  in text[0].return.lastOf[0].get",
    ],
}


def test_line15(capsys: CaptureFixture[str]):
    do_test(line15, capsys)


line16 = {
    "file": "tests/data/line/hello16.pdl",
    "errors": [
        "",
        "tests/data/line/hello16.pdl:10:3 - Type errors during spec checking:",
        "  in text[1].spec",
        "tests/data/line/hello16.pdl:10:24 - 30 should be of type <class 'str'>",
        "  in text[1].spec.carol",
    ],
}


def test_line16(capsys: CaptureFixture[str]):
    do_test(line16, capsys)


line17 = {
    "file": "tests/data/line/hello17.pdl",
    "errors": [
        "",
        "tests/data/line/hello17.pdl:4:3 - Type errors during spec checking:",
        "  in text[0].spec",
        "tests/data/line/hello17.pdl:4:3 - hello should be of type <class 'int'>",
    ],
}


def test_line17(capsys: CaptureFixture[str]):
    do_test(line17, capsys)


line18 = {
    "file": "tests/data/line/hello18.pdl",
    "errors": [
        "",
        "tests/data/line/hello18.pdl:13:3 - Error during the evaluation of ${ J == 5 }: 'J' is undefined",
        "  in text[2].until",
    ],
}


def test_line18(capsys: CaptureFixture[str]):
    do_test(line18, capsys)


line19 = {
    "file": "tests/data/line/hello19.pdl",
    "errors": [
        "",
        "tests/data/line/hello19.pdl:6:3 - Error during the evaluation of ${ models }: 'models' is undefined",
        "  in text[1].model",
    ],
}


def test_line19(capsys: CaptureFixture[str]):
    do_test(line19, capsys)


line20 = {
    "file": "tests/data/line/hello20.pdl",
    "errors": [
        "",
        "tests/data/line/hello20.pdl:3:3 - Error during the evaluation of Who is${ NAME }?: 'NAME' is undefined",
        "  in text[0]",
    ],
}


def test_line20(capsys: CaptureFixture[str]):
    do_test(line20, capsys)


line21 = {
    "file": "tests/data/line/hello21.pdl",
    "errors": [
        "",
        "tests/data/line/hello21.pdl:3:3 - Error during the evaluation of ${ QUESTION }: 'QUESTION' is undefined",
        "  in text[0].if",
    ],
}


def test_line21(capsys: CaptureFixture[str]):
    do_test(line21, capsys)


line22 = {
    "file": "tests/data/line/hello22.pdl",
    "errors": [
        "",
        "tests/data/line/hello22.pdl:4:3 - Error during the evaluation of ${ I }: 'I' is undefined",
        "  in text[0].then",
    ],
}


def test_line22(capsys: CaptureFixture[str]):
    do_test(line22, capsys)


line23 = {
    "file": "tests/data/line/hello23.pdl",
    "errors": [
        "",
        "tests/data/line/hello23.pdl:5:3 - Error during the evaluation of ${ I }: 'I' is undefined",
        "  in text[0].else",
    ],
}


def test_line23(capsys: CaptureFixture[str]):
    do_test(line23, capsys)


line24 = {
    "file": "tests/data/line/hello24.pdl",
    "errors": [
        "",
        "tests/data/line/hello24.pdl:25:5 - Error during the evaluation of Hello,${ GEN1 }: 'GEN1' is undefined",
        "  in text[3].args.sentence",
    ],
}


def test_line24(capsys: CaptureFixture[str]):
    do_test(line24, capsys)


line25 = {
    "file": "tests/data/line/hello25.pdl",
    "errors": [
        "",
        "Hello, World!",
        "tests/data/line/hello25.pdl:15 - 'sentence1' is undefined",
        "${ translateText(sentence2) }",
    ],
}

# Leaving this out for now, since we can't mock the model result
# def test_line25(capsys):
#    do_test(line25, capsys)


line26 = {
    "file": "tests/data/line/hello26.pdl",
    "errors": [
        "",
        "tests/data/line/hello26.pdl:12:7 - Lists inside the For block must be of the same length.",
        "  in text[1].input.text[0].for",
    ],
}


def test_line26(capsys: CaptureFixture[str]):
    do_test(line26, capsys)


line27 = {
    "file": "tests/data/line/hello27.pdl",
    "errors": [
        "",
        "tests/data/line/hello27.pdl:12:7 - Lists inside the For block must be of the same length.",
        "  in text[1].input.text[0].for",
    ],
}


def test_line27(capsys: CaptureFixture[str]):
    do_test(line27, capsys)


line28 = {
    "file": "tests/data/line/hello28.pdl",
    "errors": [
        "",
        "tests/data/line/hello28.pdl:9:3 - Error during the evaluation of ${ QUESTION1 }: 'QUESTION1' is undefined",
        "  in text[2]",
    ],
}


def test_line28(capsys: CaptureFixture[str]):
    do_test(line28, capsys)


line29 = {
    "file": "tests/data/line/hello29.pdl",
    "errors": [
        "",
        "tests/data/line/hello29.pdl:10:5 - Error during the evaluation of ${ QUESTION1 }: 'QUESTION1' is undefined",
        "  in text[2].data.x",
    ],
}


def test_line29(capsys: CaptureFixture[str]):
    do_test(line29, capsys)


line30 = {
    "file": "tests/data/line/hello30.pdl",
    "errors": [
        "",
        "tests/data/line/hello30.pdl:6:3 - Values inside the For block must be lists but got <class 'int'>.",
        "  in for.k",
    ],
}


def test_line30(capsys: CaptureFixture[str]):
    do_test(line30, capsys)


line31 = {
    "file": "tests/data/line/hello31.pdl",
    "errors": [
        "",
        # The program itself is an empty block with `defs:`; it used to be
        # told it lacked `function:` and `return:` as well.
        "tests/data/line/hello31.pdl:9:7 - Field not allowed: show_result",
        "  in defs.get_current_weather.return.show_result",
    ],
}


def test_line31(capsys: CaptureFixture[str]):
    do_test(line31, capsys)


line32 = {
    "file": "tests/data/line/hello32.pdl",
    "errors": [
        "",
        "tests/data/line/hello32.pdl:4:5 - Type errors during spec checking:",
        "  in defs.x.spec",
        "tests/data/line/hello32.pdl:4:5 - 1 should be of type <class 'str'>",
    ],
}


def test_line32(capsys: CaptureFixture[str]):
    do_test(line32, capsys)

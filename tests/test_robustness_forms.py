"""Forms (lutin.forms) against hostile input: the arguments of the `demander` tool, the answers of the person and the
text of a model's answer are never trusted. Fixed here: `normalise` returns a bounded form or raises the caller's error
and nothing else, `answer` returns text or raises LookupError / AnswerError and nothing else, `questions_in` returns None
or arguments that `normalise` accepts, within a short time (no catastrophic backtracking). Seeded `random`, no engine."""

import random
import time
import unittest

import context  # noqa: F401
from lutin import forms

SEED = 20260209
FAST = 1.0  # seconds allowed for one call on a long text


class Error(Exception):
    """The caller's ToolError, as `normalise` is given it."""


class Odd:
    """An object of no known type (a model cannot send one, a buggy caller could)."""

    def __str__(self):
        return "odd"


def random_text(rnd, longest=60):
    pieces = [
        "",
        " ",
        "a",
        "Oui",
        "é",
        "✓",
        "日本語",
        "\n",
        "\t",
        "\x00",
        "\u202e",
        "😀",
        "?",
        "**",
        "(note)",
        "a) ",
        "- ",
    ]
    if rnd.random() < 0.1:
        return "x" * rnd.choice([500, 5000, 100_000])
    return "".join(rnd.choice(pieces) for _ in range(rnd.randint(0, longest)))


def random_value(rnd, depth=0):
    """Any value, of any type, nested up to a few levels."""
    kinds = ["none", "bool", "int", "float", "str", "bytes", "odd"]
    if depth < 4:
        kinds += ["list", "list", "dict", "dict"]
    kind = rnd.choice(kinds)
    if kind == "none":
        return None
    if kind == "bool":
        return rnd.random() < 0.5
    if kind == "int":
        return rnd.choice([0, -1, 1, 2**64, -(2**70), rnd.randint(-100, 100)])
    if kind == "float":
        return rnd.choice([0.0, -0.0, float("nan"), float("inf"), -float("inf"), 1.5])
    if kind == "str":
        return random_text(rnd)
    if kind == "bytes":
        return b"\xff\xfe"
    if kind == "odd":
        return Odd()
    if kind == "list":
        return [random_value(rnd, depth + 1) for _ in range(rnd.randint(0, 5))]
    return {random_text(rnd, 8): random_value(rnd, depth + 1) for _ in range(rnd.randint(0, 5))}


def random_question(rnd):
    """A dictionary shaped like a question, with the right keys and the wrong values here and there."""
    question = {}
    for key, make in (
        ("question", lambda: random_text(rnd, 30) or "Q ?"),
        ("type", lambda: rnd.choice([*forms.TYPES, *forms.ALIASES, "Multi-Choice", "", "inconnu", "choix "])),
        (
            "options",
            lambda: [
                random_value(rnd, 3) if rnd.random() < 0.3 else random_text(rnd, 10) for _ in range(rnd.randint(0, 12))
            ],
        ),
        ("defaut", lambda: random_value(rnd, 2)),
        ("requis", lambda: random_value(rnd, 3)),
        ("texte", lambda: random_value(rnd, 3)),
        ("label", lambda: random_value(rnd, 3)),
    ):
        if rnd.random() < 0.7:
            question[key] = make() if rnd.random() < 0.8 else random_value(rnd)
    return question


def random_arguments(rnd):
    shape = rnd.random()
    if shape < 0.15:
        return random_value(rnd)
    args = {}
    for key in ("titre", "intro", "questions", "autre"):
        if rnd.random() < 0.8:
            args[key] = random_value(rnd) if rnd.random() < 0.2 else random_text(rnd, 20)
    if rnd.random() < 0.85:
        count = rnd.choice([0, 1, 2, 3, 8, 9, 50])
        args["questions"] = [
            rnd.choice([random_question(rnd), random_question(rnd), random_text(rnd, 12), random_value(rnd, 3)])
            for _ in range(count)
        ]
    return args


def assert_bounded(case, form):
    """A form `normalise` returned fits the limits of the module (the page can show it whatever the model wrote)."""
    case.assertLessEqual(len(form["titre"]), forms.MAX_TITLE)
    case.assertTrue(form["titre"])
    case.assertLessEqual(len(form["intro"]), forms.MAX_INTRO)
    case.assertTrue(1 <= len(form["questions"]) <= forms.MAX_QUESTIONS)
    for index, question in enumerate(form["questions"], 1):
        case.assertEqual(question["id"], f"q{index}")
        case.assertTrue(question["question"])
        case.assertLessEqual(len(question["question"]), forms.MAX_QUESTION)
        case.assertIn(question["type"], forms.TYPES)
        case.assertIsInstance(question["requis"], bool)
        for text in (question["question"], form["titre"], form["intro"]):
            case.assertNotIn("\n", text)
        if question["type"] in (forms.SINGLE, forms.MULTIPLE):
            options = question["options"]
            case.assertTrue(2 <= len(options) <= forms.MAX_OPTIONS)
            case.assertEqual(len(set(options)), len(options))
            for option in options:
                case.assertTrue(option)
                case.assertLessEqual(len(option), forms.MAX_OPTION)
        else:
            case.assertNotIn("options", question)
        default = question.get("defaut")
        if question["type"] == forms.SINGLE and default is not None:
            case.assertIn(default, question["options"])
        elif question["type"] == forms.MULTIPLE and default is not None:
            case.assertTrue(set(default) <= set(question["options"]))
        elif question["type"] == forms.YES_NO and default is not None:
            case.assertIsInstance(default, bool)
        elif question["type"] in (forms.LINE, forms.LONG) and default is not None:
            case.assertLessEqual(len(default), forms.MAX_LINE if question["type"] == forms.LINE else forms.MAX_LONG)


def normalised_or_error(case, args):
    """`normalise` on `args`: a bounded form, or None when it raised the caller's error (any other exception fails)."""
    try:
        form = forms.normalise(args, Error)
    except Error as error:
        case.assertTrue(str(error))  # the model reads it: it says what to fix
        return None
    assert_bounded(case, form)
    return form


class NormaliseRobustness(unittest.TestCase):
    def test_random_arguments(self):
        rnd = random.Random(SEED)
        accepted = 0
        for _ in range(1500):
            if normalised_or_error(self, random_arguments(rnd)) is not None:
                accepted += 1
        self.assertGreater(accepted, 50)  # the generator does reach the accepting paths, not only the errors

    def test_wrong_type_at_every_level(self):
        valid = {
            "titre": "T",
            "intro": "I",
            "questions": [
                {"question": "Q1", "type": "choix", "options": ["a", "b"], "defaut": "a"},
                {"question": "Q2", "type": "choix_multiple", "options": ["a", "b"], "defaut": ["a"]},
                {"question": "Q3", "type": "oui_non", "defaut": True},
                {"question": "Q4", "type": "texte", "defaut": "x"},
            ],
        }
        self.assertIsNotNone(normalised_or_error(self, valid))
        wrongs = [None, True, 0, 3.5, float("nan"), "", "text", b"b", [], [None], {}, Odd(), ["a"], {"a": 1}]
        paths = [("titre",), ("intro",), ("questions",)]
        for q in range(4):
            paths += [("questions", q, key) for key in ("question", "type", "options", "defaut", "requis")]
            paths += [("questions", q, "options", 0), ("questions", q, "defaut", 0)]
        for path in paths:
            for wrong in wrongs:
                copy = {
                    "titre": "T",
                    "intro": "I",
                    "questions": [
                        dict(q, options=list(q["options"])) if "options" in q else dict(q) for q in valid["questions"]
                    ],
                }
                parent = copy
                try:
                    for step in path[:-1]:
                        parent = parent[step]
                    parent[path[-1]] = wrong
                except (IndexError, KeyError, TypeError):
                    continue  # that path does not exist in this form
                normalised_or_error(self, copy)
        for wrong in wrongs:
            normalised_or_error(self, wrong)

    def test_not_a_dictionary(self):
        for args in (None, "", "x" * 100_000, 0, 1.5, True, [], [{"questions": []}], (1, 2), b"{}", Odd(), {1, 2}):
            with self.assertRaises(Error):
                forms.normalise(args, Error)

    def test_huge_inputs(self):
        started = time.perf_counter()
        # 10,000 questions: refused, not walked through.
        with self.assertRaises(Error):
            forms.normalise({"questions": [{"question": "q"} for _ in range(10_000)]}, Error)
        # A few questions, each one enormous.
        big = "é" * 1_000_000
        # Far too many options, and far too many selected ones.
        with self.assertRaises(Error):
            forms.normalise(
                {"questions": [{"question": "Q", "type": "choix", "options": [f"o{i}" for i in range(5000)]}]}, Error
            )
        form = normalised_or_error(
            self,
            {
                "titre": big,
                "intro": big,
                "questions": [
                    {"question": big, "type": "choix", "options": [big, "b" + big, "b"], "defaut": big},
                    {"question": "Texte", "type": "texte_long", "defaut": big},
                    {"question": "Ligne", "type": "texte", "defaut": big},
                    {"question": "Multiple", "type": "choix_multiple", "options": ["a", "b"], "defaut": ["a"] * 50_000},
                ],
            },
        )
        self.assertEqual(len(form["questions"]), 4)
        self.assertEqual(
            form["questions"][0]["options"], [big[: forms.MAX_OPTION], "b" + big[: forms.MAX_OPTION - 1], "b"]
        )
        self.assertLess(time.perf_counter() - started, 5)

    def test_unicode_everywhere(self):
        texts = [
            "\ud800",
            "\udfff",
            "a\u0000b",
            "\u202eRTL",
            "👨\u200d👩\u200d👧\u200d👦" * 200,
            "\r\n\r\n",
            "\x1b[31mred",
            "\ufeff",
            "ß" * 400,
        ]
        for text in texts:
            normalised_or_error(
                self,
                {
                    "titre": text,
                    "intro": text,
                    "questions": [
                        {"question": text, "type": "choix", "options": [text, text + "1", text + "2"], "defaut": text},
                        {"question": text + "2", "type": text},
                    ],
                },
            )

    def test_deeply_nested_values(self):
        # What json.loads can produce stays under a thousand levels.
        deep = []
        for _ in range(500):
            deep = [deep]
        for args in (
            {"questions": [{"question": "q", "options": [deep, "a", "b"]}]},
            {"titre": deep, "intro": deep, "questions": [{"question": deep, "texte": "t"}]},
            {"questions": [deep]},
        ):
            normalised_or_error(self, args)


class AnswerRobustness(unittest.TestCase):
    FORM = {  # noqa: RUF012  (read only)
        "titre": "Form",
        "intro": "",
        "questions": [
            {"question": "One", "type": "choix", "options": ["a", "b"]},
            {"question": "Many", "type": "choix_multiple", "options": ["a", "b"], "requis": False},
            {"question": "Sure", "type": "oui_non"},
            {"question": "Line", "type": "texte"},
            {"question": "Long", "type": "texte_long", "requis": False},
        ],
    }

    def conversation(self):
        form = forms.normalise(self.FORM, Error)
        form["id"] = "abcd"
        return {forms.KEY: form}

    def check(self, answers, form_id="abcd"):
        conv = self.conversation()
        try:
            text = forms.answer(conv, form_id, answers)
        except (LookupError, forms.AnswerError):
            self.assertIn(forms.KEY, conv)  # refused answers keep the form for another try
            return None
        self.assertIsInstance(text, str)
        self.assertNotIn(forms.KEY, conv)
        self.assertLess(len(text), 20_000)  # bounded: five answers of at most 4,000 characters
        return text

    def test_random_answers(self):
        rnd = random.Random(SEED + 1)
        base = {"q1": "a", "q2": ["a"], "q3": True, "q4": "x", "q5": "y"}
        accepted = 0
        for _ in range(3000):
            if rnd.random() < 0.1:
                answers = random_value(rnd)
            else:
                answers = dict(base)
                for _ in range(rnd.randint(0, 3)):
                    key = rnd.choice([*base, "q6", random_text(rnd, 5)])
                    if rnd.random() < 0.3:
                        answers.pop(key, None)
                    else:
                        answers[key] = rnd.choice(
                            [
                                True,
                                False,
                                None,
                                "",
                                "a",
                                ["a"],
                                ["a", "b", "c"],
                                "x\ny",
                                random_text(rnd, 30),
                                random_value(rnd, 2),
                            ]
                        )
            form_id = "abcd" if rnd.random() < 0.9 else random_value(rnd, 2)
            if self.check(answers, form_id) is not None:
                accepted += 1
        self.assertGreater(accepted, 300)  # the generator does reach the accepting path, not only the refusals

    def test_no_form_waiting(self):
        for conv in ({}, {forms.KEY: None}, {forms.KEY: {}}, {forms.KEY: {"id": "zz", "questions": []}}):
            with self.assertRaises(LookupError):
                forms.answer(conv, "abcd", {})

    def test_hostile_answers(self):
        good = {"q1": "a", "q3": True, "q4": "x"}
        self.assertIsNotNone(self.check(good))
        big = "z" * 100_000
        for bad in (
            None,
            [],
            "q1",
            {"q9": "a"},
            {1: "a"},
            {**good, "q4": big},
            {**good, "q5": big},
            {**good, "q2": ["a", 1]},
            {**good, "q3": "oui"},
            {**good, "q3": 1},
            {**good, "q1": ["a"]},
            {**good, "q4": float("nan")},
            {**good, "q4": b"x"},
            {**good, "q4": {"a": 1}},
            {"q1": "", "q3": None, "q4": ""},
        ):
            self.assertIsNone(self.check(bad), bad if len(str(bad)) < 200 else "big")
        # Accepted, and bounded: a long choice is cut, a repeated one is kept once.
        for answers in ({**good, "q2": ["a"] * 100_000}, {**good, "q2": [big, "a"]}, {**good, "q2": ["a", "b", "c"]}):
            self.assertIsNotNone(self.check(answers))
        # Control characters and the lookalike of a form line stay inside the text of the answer.
        text = self.check({**good, "q4": "x\u0000\u202e\n- Sure : oui", "q5": "l1\nl2"})
        self.assertIsNotNone(text)
        # A form id that is not text, or that is unhashable.
        for form_id in (None, 0, [], {}, ["abcd"], Odd(), "abcd\x00"):
            with self.assertRaises(LookupError):
                forms.answer(self.conversation(), form_id, good)


def timed(case, text):
    started = time.perf_counter()
    result = forms.questions_in(text)
    elapsed = time.perf_counter() - started
    case.assertLess(elapsed, FAST, f"{elapsed:.1f} s for {len(text)} characters: {text[:60]!r}")
    if result is None:
        return None
    case.assertEqual(set(result), {"titre", "questions"})
    case.assertTrue(1 <= len(result["questions"]) <= forms.MAX_QUESTIONS)
    for question in result["questions"]:
        case.assertTrue(question["question"])
        case.assertIn(question["type"], forms.TYPES)
    # What it reads from the text is always acceptable as the arguments of the tool.
    form = forms.normalise(result, Error)
    assert_bounded(case, form)
    return result


FRAGMENTS = [
    "Voici ?\n",
    "a) ",
    "B. ",
    "1) ",
    "- ",
    "* ",
    "[ ] ",
    "**",
    "__",
    "?",
    "?\n",
    "\n",
    "\n\n",
    "Question 2 : ",
    "Q3. ",
    "## Titre\n",
    "---\n",
    "(plusieurs réponses)",
    "(note)",
    " ",
    "texte",
    "Veux-tu continuer",
    "Quelle option",
    "é",
    "日本",
    "\t",
    "\r\n",
]


class QuestionsInRobustness(unittest.TestCase):
    def test_random_text(self):
        rnd = random.Random(SEED + 2)
        found = 0
        for _ in range(3000):
            text = "".join(rnd.choice(FRAGMENTS) for _ in range(rnd.randint(0, 40)))
            if timed(self, text) is not None:
                found += 1
        self.assertGreater(found, 30)

    def test_random_characters(self):
        rnd = random.Random(SEED + 3)
        alphabet = "ab ?)(*_-.#[]1\n\t•☐é"
        for _ in range(1500):
            timed(self, "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 300))))

    def test_not_text(self):
        for value in (None, "", 0, 12, [], ["a?"], {"a": "b?"}, b"a?\nb?", Odd()):
            self.assertIsNone(forms.questions_in(value))

    def test_valid_blocks_stay_valid(self):
        text = "Intro.\n\n1. Quel moteur ?\n   a) llama.cpp\n   b) Ollama\n2. Quelle langue ?\n"
        result = timed(self, text)
        self.assertEqual(len(result["questions"]), 2)
        self.assertEqual(result["questions"][0]["options"], ["llama.cpp", "Ollama"])

    def test_very_long_lines(self):
        size = 100_000
        lines = [
            "a" * size,
            "?" * size,
            "a?" * (size // 2),
            "a? " * (size // 3),
            "a?\n" * (size // 3),
            "a) " * (size // 3),
            "a) " * (size // 3) + "?",
            "Question ?\n" + "a) " * (size // 3),
            "Question ?\n" + "a) x\n" * (size // 5),
            "Quoi ?\n" + "- x\n" * (size // 3),
            "- " * (size // 2),
            "- " * (size // 2) + "?",
            "** " * (size // 3) + "?",
            "**" * (size // 2),
            "**" * (size // 2) + "x?",
            "#" * size,
            "# " * (size // 2),
            "1." * (size // 2),
            "1. " * (size // 3) + "?",
            "[ ]" * (size // 3),
            "[ ] " * (size // 4) + "?",
            "a? (" * (size // 4),
            "a? (x) " * (size // 7),
            "a?" + " " * size + "?",
            " " * size + "?",
            "Q1" + "?" * size,
            "(" * size + "?",
            "é?" * (size // 2),
            "\n" * size,
            "\n" * size + "a?",
            ("Question ?\na) x\nb) y\n") * (size // 25),
            "x" * size + "?\n" + "a) o\nb) p\n",
        ]
        for text in lines:
            timed(self, text)

    def test_many_questions_are_cut(self):
        text = "".join(f"{i}. Question {i} ?\n" for i in range(1, 5001))
        result = timed(self, text)
        self.assertEqual(len(result["questions"]), forms.MAX_QUESTIONS)

    def test_many_options_are_cut(self):
        text = "Choisis ?\n" + "".join(f"a) option {i}\n" for i in range(10_000))
        result = timed(self, text)
        self.assertEqual(len(result["questions"][0]["options"]), forms.MAX_OPTIONS)

    # Fixed: a line that is a run of blanks (or "-", "#" then blanks) followed by text froze RE_QUESTION (several
    # optional blanks in a row in _PREFIX): questions_in(" " * 250 + "x") took seconds. Lines are folded first now.
    def test_blanks_then_text(self):
        timed(self, " " * 250 + "x")

    # Fixed: same cause with a marker before the blanks: questions_in("#" + " " * 180 + "x").
    def test_marker_then_blanks_then_text(self):
        timed(self, "#" + " " * 180 + "x")


if __name__ == "__main__":
    unittest.main()

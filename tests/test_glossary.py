"""The glossary keeps step with the domain language (keep docs/glossary.md in step with the ADR).

Every type named in backticks in the ADR's bounded-contexts table must have a glossary entry: a row whose
term is the type in plain words (PermittedAssignment -> "Permitted assignment"), or the type's own name in
backticks somewhere in the glossary."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADR = ROOT / "docs" / "adr" / "0001-founding-decisions.md"
GLOSSARY = ROOT / "docs" / "glossary.md"


def context_types(adr_text):
    section = adr_text.split("## Bounded contexts", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("| **")]
    names = set()
    for row in rows:
        main_types = row.rstrip("|").split("|")[-1]
        names.update(re.findall(r"`([A-Z][A-Za-z]+)`", main_types))
    return names


def plain_words(name):
    words = re.findall(r"[A-Z][a-z]*", name)
    return " ".join([words[0]] + [w.lower() for w in words[1:]])


def glossary_terms(glossary_text):
    return {line.split("|")[1].strip().lower() for line in glossary_text.splitlines()
            if line.startswith("| ") and not line.startswith("| Term") and not line.startswith("|---")}


class GlossaryTests(unittest.TestCase):
    def test_the_adr_names_its_types(self):
        self.assertGreater(len(context_types(ADR.read_text(encoding="utf-8"))), 10)

    def test_every_context_type_has_a_glossary_entry(self):
        glossary = GLOSSARY.read_text(encoding="utf-8")
        terms = glossary_terms(glossary)
        missing = sorted(name for name in context_types(ADR.read_text(encoding="utf-8"))
                         if plain_words(name).lower() not in terms and f"`{name}`" not in glossary)
        self.assertEqual(missing, [], f"add these to docs/glossary.md: {missing}")

    def test_plain_words(self):
        self.assertEqual(plain_words("PermittedAssignment"), "Permitted assignment")
        self.assertEqual(plain_words("Run"), "Run")


if __name__ == "__main__":
    unittest.main()

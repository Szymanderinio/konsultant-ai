"""Customers in the test data are invented, so an e-mail address there must reach nobody."""

import re

import pytest

from konsultant_ai.corpus.build import ROOT

ADDRESS = re.compile(r"[\w.+-]+@(?:[\w-]+\.)+[a-z]{2,}", re.IGNORECASE)
# Reserved for examples and tests by RFC 2606, so nobody can own a mailbox there.
NOBODY = re.compile(r"[@.](?:example|test|invalid|example\.(?:com|net|org))$", re.IGNORECASE)
# The line that the commit hook refuses, and the address of a repository.
NO_CUSTOMER = {"noreply@anthropic.com", "git@github.com"}
FOLDERS = ("eval", "experiments", "tests")


def reachable(text: str) -> list[str]:
    found = [match.group() for match in ADDRESS.finditer(text)]
    return [one for one in found if not NOBODY.search(one) and one not in NO_CUSTOMER]


@pytest.mark.parametrize(
    ("address", "found"),
    [
        ("jan.kowalski@" + "poczta.pl", True),
        ("Jan+auto@" + "Biuro.Poczta.PL", True),
        ("jan@" + "example.pl", True),
        ("jan@" + "myexample.com", True),
        ("jan@poczta.example", False),
        ("jan@example.com", False),
    ],
)
def test_an_address_that_somebody_may_own_is_found(address: str, *, found: bool) -> None:
    assert reachable(f"Piszcie na {address}, dziękuję.") == ([address] if found else [])


def test_no_address_in_the_test_data_can_belong_to_somebody() -> None:
    files = [
        file
        for folder in FOLDERS
        for file in (ROOT / folder).rglob("*")
        if file.suffix in {".jsonl", ".json", ".py", ".md"}
    ]
    assert ROOT / "eval" / "personal.jsonl" in files
    found = {
        str(file.relative_to(ROOT)): addresses
        for file in files
        if (addresses := reachable(file.read_text(encoding="utf-8")))
    }
    assert found == {}

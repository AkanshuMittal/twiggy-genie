"""The guard that keeps automated tests away from the real database."""

import pytest

from tests.conftest import _test_database_url

REAL = "postgresql://u:p@ep-cool-name.aws.neon.tech/neondb?sslmode=require"


@pytest.mark.parametrize(
    "test_url",
    [
        REAL,
        "postgresql://other:pw@ep-cool-name.aws.neon.tech/neondb",
        "postgresql://u:p@ep-cool-name-pooler.aws.neon.tech/neondb",
    ],
)
def test_the_real_database_is_never_used_for_tests(monkeypatch, test_url):
    monkeypatch.setenv("DATABASE_URL", REAL)
    monkeypatch.setenv("TEST_DATABASE_URL", test_url)
    assert _test_database_url() == ""


def test_a_separate_database_is_accepted(monkeypatch):
    separate = REAL.replace("/neondb", "/twiggy_test")
    monkeypatch.setenv("DATABASE_URL", REAL)
    monkeypatch.setenv("TEST_DATABASE_URL", separate)
    assert _test_database_url() == separate
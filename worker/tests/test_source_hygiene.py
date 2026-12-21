"""Source files compile without warnings: an invalid escape such as '\\s' in a plain string is a SyntaxWarning
today and an error in a later Python."""
import pathlib
import warnings


def test_no_syntax_warnings():
    root = pathlib.Path(__file__).resolve().parents[1]
    found = []
    for f in sorted((root / "greenorb_worker").rglob("*.py")) + sorted((root / "tests").rglob("*.py")):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            compile(f.read_text(encoding="utf-8"), str(f), "exec")
        found += [f"{f.name}:{w.lineno} {w.message}" for w in caught]
    assert found == []

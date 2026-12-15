"""One function may contain several signals, independent of parametrization."""
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
from scripts.measure_html_tests import measure


def test_separate_markup_from_content_semantics_and_source():
    path = "tests/test_example.py"
    source = b"""
class TestPage:
    def test_mixed(self):
        assert '<summary>Open</summary>' in html
        assert 'role="button"' in page
        assert 'Open' in response.text

    def test_semantics(self):
        assert page.find(".//button[@name='submit']") is not None
        assert "Save" in visible

def test_code():
    code = Path("src/example.py").read_text()
    assert '<button>' in code
"""
    assert measure([(path, source)])[path] == {
        "markup": {"TestPage.test_mixed"},
        "content": {"TestPage.test_mixed", "TestPage.test_semantics"},
        "implementation": {"test_code"},
    }

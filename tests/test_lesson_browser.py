"""A tutor page's lesson in the margin (client/tutor-lesson.js, client/margin.js: lessonEls; R-283): a reply's text as
its section shows it, its rows set in, what it offers to forget, and a reply stopped or failed kept out of the lesson.
In headless Chrome. Marked `browser`."""

import pytest

from browser_check import check_names, run_check_page

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_check_page(tmp_path_factory.mktemp("web"), "lesson-check.html")


@pytest.mark.parametrize("name", check_names("lesson-check.html"))
def test_lesson_browser_check(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] is None, results[name]

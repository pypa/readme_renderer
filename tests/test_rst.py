import io
from pathlib import Path

import pytest
from docutils.core import publish_parts
from docutils.utils import SystemMessage

from readme_renderer.rst import SETTINGS, render


@pytest.mark.parametrize(
    ("rst_filename", "html_filename"),
    [
        (pytest.param(fn, fn.with_suffix(".html"), id=fn.name))
        for fn in Path(__file__).parent.glob("fixtures/test_*.rst")
    ],
)
def test_rst_fixtures(rst_filename, html_filename):
    # Get our Markup
    with open(rst_filename, encoding='utf-8') as f:
        rst_markup = f.read()

    # Get our expected
    with open(html_filename, encoding="utf-8") as f:
        expected = f.read()

    out = render(rst_markup)

    if "<" in expected:
        assert out == expected
    else:
        assert out is None


def test_rst_001():
    assert render('Hello') == '<p>Hello</p>\n'


def test_rst_002():
    assert render('http://mymalicioussite.com/') == (
        '<p><a href="http://mymalicioussite.com/" rel="nofollow">'
        'http://mymalicioussite.com/</a></p>\n'
    )


def test_rst_raw():
    warnings = io.StringIO()
    assert render("""
.. raw:: html
    <script>I am evil</script>

""", stream=warnings) is None

    assert '"raw" directive disabled' in warnings.getvalue()


def test_rst_empty_file():
    warnings = io.StringIO()
    assert render("", stream=warnings) is None

    assert "No content rendered from RST source." in warnings.getvalue()


def test_rst_header_only():
    """A document consisting of only a top-level heading renders that
    heading, rather than being treated as empty."""
    warnings = io.StringIO()
    rendered = render("""
Header
======
""", stream=warnings)

    assert rendered is not None
    assert warnings.getvalue() == ""


def test_header_and_malformed_emits_docutils_warning_only():
    warnings = io.StringIO()
    assert render("""
Header
======

======
""", stream=warnings) is None

    assert len(warnings.getvalue().splitlines()) == 1
    assert "No content rendered from RST source." not in warnings.getvalue()


@pytest.mark.parametrize(
    "markup",
    [
        pytest.param("", id="empty"),
        pytest.param(".. raw:: html\n\n   x\n", id="docutils-warning"),
    ],
)
def test_failed_render_with_unseekable_stream(markup):
    """
    The CLI passes ``sys.stderr`` as the stream, and a piped ``sys.stderr``
    can't ``tell()``.
    """
    class Unseekable(io.StringIO):
        def tell(self):
            raise io.UnsupportedOperation

    warnings = Unseekable()
    assert render(markup, stream=warnings) is None

    assert warnings.getvalue()


def test_own_readme():
    """Render the project's README.rst from root."""
    readme = Path(__file__).parent.parent / "README.rst"
    rendered = render(readme.read_text(encoding="utf-8"))
    assert rendered is not None


def test_image_with_scale_and_url_does_not_abort_render():
    """
    Issue #304: an rST image with :scale: and a remote URL must not abort
    the render. docutils tries to read the image to compute scaled size;
    with file_insertion_enabled=False that emits a WARNING/2 which our
    halt_level=2 turns into a fatal SystemMessage. The image should
    render without scale-derived dimensions instead.
    """
    warnings = io.StringIO()
    rendered = render(
        ".. image:: https://example.com/badge.svg\n"
        "    :scale: 50%\n",
        stream=warnings,
    )
    assert rendered is not None
    assert '<img' in rendered
    assert 'https://example.com/badge.svg' in rendered


def test_image_with_scale_and_explicit_dimensions_renders():
    """
    Regression guard for the scale-with-full-dims path, which bypasses
    read_size_with_PIL entirely (image_size short-circuits when both
    width and height are present). Locks in "renders without crashing";
    does not assert how :scale: is applied to the dimensions.
    """
    warnings = io.StringIO()
    rendered = render(
        ".. image:: https://example.com/badge.png\n"
        "    :width: 200px\n"
        "    :height: 100px\n"
        "    :scale: 50%\n",
        stream=warnings,
    )
    assert rendered is not None
    assert '<img' in rendered
    assert 'https://example.com/badge.png' in rendered


@pytest.mark.parametrize("via", ["cwd", "env"])
def test_docutils_config_files_are_ignored(tmp_path, monkeypatch, via):
    """
    A docutils.conf in the working directory, or one named by
    DOCUTILSCONFIG, must not re-enable what SETTINGS turns off.
    """
    conf = tmp_path / "docutils.conf"
    conf.write_text(
        "[general]\nraw-enabled: yes\nfile-insertion-enabled: yes\n"
    )
    included = tmp_path / "included.txt"
    included.write_text("included")
    if via == "cwd":
        monkeypatch.delenv("DOCUTILSCONFIG", raising=False)
        monkeypatch.chdir(tmp_path)
    else:
        monkeypatch.setenv("DOCUTILSCONFIG", str(conf))

    assert render(f".. include:: {included}\n") is None
    assert render(".. raw:: html\n\n   <b>raw</b>\n") is None


@pytest.mark.parametrize(
    "first",
    [
        pytest.param(".. role:: code(emphasis)\n\n:code:`a`\n", id="renders"),
        pytest.param(
            ".. role:: code(raw)\n   :format: html\n\n:code:`a`\n", id="fails"
        ),
    ],
)
def test_roles_do_not_leak_between_renders(first):
    """
    Docutils keeps roles defined by a document in a module-level registry,
    so one document could redefine a role for every later render.
    """
    render(first)

    assert render(":code:`b`\n") == "<p><code>b</code></p>\n"


def test_default_role_left_by_another_caller_is_dropped():
    """
    Docutils only resets a document's default role when a parse completes,
    so another docutils caller in the process can leave one behind.
    """
    with pytest.raises(SystemMessage):
        publish_parts(
            ".. default-role:: emphasis\n\n.. raw:: html\n\n   x\n",
            settings_overrides={**SETTINGS, "warning_stream": io.StringIO()},
        )

    assert render("`x`\n") == "<p><cite>x</cite></p>\n"

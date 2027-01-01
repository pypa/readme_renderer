import io
import sys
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


@pytest.mark.parametrize(
    "markup",
    [
        pytest.param(".. include:: {dir}/secret.xml\n", id="include"),
        pytest.param(
            ".. include:: {dir}/secret.xml\n   :literal:\n",
            id="include-literal",
        ),
        pytest.param(
            ".. csv-table:: t\n   :file: {dir}/secret.xml\n", id="csv-file"
        ),
        pytest.param(
            ".. csv-table:: t\n   :url: file://{dir}/secret.xml\n", id="csv-url"
        ),
        pytest.param(
            ".. raw:: html\n   :file: {dir}/secret.xml\n", id="raw-file"
        ),
        pytest.param(
            ".. raw:: html\n   :url: file://{dir}/secret.xml\n", id="raw-url"
        ),
        pytest.param(
            ".. image:: {dir}/secret.svg\n   :loading: embed\n",
            id="image-embed",
        ),
        pytest.param(
            ".. image:: {dir}/secret.xml#.svg\n   :loading: embed\n",
            id="image-embed-fragment",
        ),
        pytest.param(
            ".. figure:: {dir}/secret.svg\n   :loading: embed\n",
            id="figure-embed",
        ),
        pytest.param(
            "|x|\n\n.. |x| image:: {dir}/secret.svg\n   :loading: embed\n",
            id="substitution-image-embed",
        ),
    ],
)
def test_local_files_are_not_read(tmp_path, markup):
    """
    No directive may pull a local file into the rendered output.

    Docutils enforces this through ``file_insertion_enabled`` and
    ``raw_enabled`` in SETTINGS. The embed cases also need docutils 0.23.1
    or later, which made image embedding honor ``file_insertion_enabled``
    (CVE-2026-144965).
    """
    content = "<svg xmlns='http://www.w3.org/2000/svg'><text>secret</text></svg>"
    (tmp_path / "secret.xml").write_text(content)
    (tmp_path / "secret.svg").write_text(content)

    assert render(markup.format(dir=tmp_path)) is None


def test_include_does_not_import_a_parser_module(tmp_path, monkeypatch):
    """
    The ``:parser:`` option of ``include`` names a Python module. Docutils
    before 0.23.2 imported it even with ``file_insertion_enabled`` off.
    """
    (tmp_path / "included_parser.py").write_text("Parser = None\n")
    # The include target exists, so docutils would reach the import if file
    # insertion were enabled.
    included = tmp_path / "included.rst"
    included.write_text("included\n")
    monkeypatch.syspath_prepend(tmp_path)

    markup = f".. include:: {included}\n   :parser: included_parser\n"
    assert render(markup) is None
    assert "included_parser" not in sys.modules


@pytest.mark.parametrize(
    "markup",
    [
        pytest.param(
            # A data URI names its own MIME type, so reaching the <object>
            # branch doesn't depend on the system's mime.types.
            ".. image:: data:application/x-shockwave-flash,x\n"
            "   :alt: <img src=x onerror=alert(1)>\n",
            id="object-alt-text",
        ),
        pytest.param(
            ".. image:: https://example.com/a.mp4\n"
            "   :alt: <img src=x onerror=alert(1)>\n",
            id="video-alt-text",
        ),
        pytest.param(
            '.. image:: https://example.com/"><img/src=x/onerror=alert(1)>.mp4\n'
            "   :alt: video\n",
            id="video-fallback-uri",
        ),
    ],
)
def test_image_options_do_not_inject_html(markup):
    """
    Image alt text and URIs must not become markup in the rendered output.

    Docutils does the escaping: alt text since 0.23.1 (CVE-2026-144966) and
    the video fallback link since 0.23.2. ``clean()`` strips scripts and
    event handlers either way, but it would let an injected ``<img>`` through.
    """
    rendered = render(markup)

    assert rendered is not None
    assert "<img" not in rendered

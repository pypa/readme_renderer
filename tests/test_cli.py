import io
import pathlib
import sys
import tempfile
from unittest import mock

import pytest

from readme_renderer.__main__ import main


@pytest.fixture(params=["test_CommonMark_001.md", "test_rst_003.rst",
                        "test_GFM_001.md", "test_txt_001.txt"])
def input_file(request):
    path = pathlib.Path("tests/fixtures", request.param)
    # Skip markdown tests if the comrak optional dependency is not installed.
    if path.suffix == ".md":
        pytest.importorskip("comrak")
    return path


@pytest.mark.parametrize("output_file", [False, True])
def test_cli_input_file(input_file, output_file):
    with mock.patch("builtins.print") as print_:
        if output_file:
            with tempfile.TemporaryDirectory() as tmpdir:
                output = pathlib.Path(tmpdir) / "output.html"
                main(["-o", str(output), str(input_file)])
                with output.open() as fp:
                    result = fp.read()
        else:
            main([str(input_file)])

    print_.assert_called_once()
    (result,), kwargs = print_.call_args

    with input_file.with_suffix(".html").open() as fp:
        expected = fp.read()
    assert result.strip() == expected.strip()

    if output_file:
        assert kwargs["file"].name == str(output)


def test_cli_invalid_format():
    with mock.patch("pathlib.Path.open"), \
            pytest.raises(ValueError, match="invalid README format: invalid"):
        main(["no-file.invalid"])


def test_cli_explicit_format(input_file, tmp_path):
    fmt = input_file.suffix.lstrip(".")

    temp_input = tmp_path / "invalid.invalid"
    temp_input.write_text(input_file.read_text())

    with mock.patch("builtins.print") as print_:
        main(["-f", fmt, str(temp_input)])
        (result,), _ = print_.call_args

    with input_file.with_suffix(".html").open() as fp:
        assert result.strip() == fp.read().strip()


@pytest.mark.parametrize("package, contains", [
    ("readme_renderer", "Readme Renderer is a library that will safely render"),
    ("docutils", "Docutils is a modular system for processing documentation"),
])
def test_cli_package(package, contains):
    with mock.patch("builtins.print") as print_:
        main(["-p", package])
        print_.assert_called_once()
        (result,), _ = print_.call_args
    assert contains in result


def test_cli_stdin_matches_file(input_file, capsys, monkeypatch):
    """Piping a README renders the same document as reading it from a path."""
    main([str(input_file)])
    expected = capsys.readouterr()
    monkeypatch.setattr(sys, "stdin", io.StringIO(input_file.read_text()))
    main(["--format", input_file.suffix[1:], "-"])
    assert capsys.readouterr() == expected


@pytest.mark.parametrize("opts, error", [
    ([], "--format is required"),
    (["--package", "--format", "txt"], "--package cannot read"),
])
def test_cli_stdin_usage_errors(opts, error, capsys, monkeypatch):
    # Reject ambiguous invocations without blocking for input.
    stream = mock.Mock(spec=io.StringIO)
    monkeypatch.setattr(sys, "stdin", stream)
    with pytest.raises(SystemExit) as exc:
        main([*opts, "-"])
    assert exc.value.code == 2
    assert error in capsys.readouterr().err
    stream.read.assert_not_called()


def test_cli_stdin_render_failure_preserves_output(tmp_path, monkeypatch):
    destination = tmp_path / "preview.html"
    destination.write_text("previous preview")
    monkeypatch.setattr(sys, "stdin", io.StringIO(".. no-such-directive:: text"))
    with pytest.raises(SystemExit) as exc:
        main(["-f", "rst", "-o", str(destination), "-"])
    assert exc.value.code == 1
    assert destination.read_text() == "previous preview"

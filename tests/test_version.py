import importlib.util
import re
import tomllib
from pathlib import Path

import pytest

import arcturus
from arcturus.app import parse_args

ROOT = Path(__file__).resolve().parent.parent

# packaging/ is a folder of build scripts, not a Python package; load the script by path.
_spec = importlib.util.spec_from_file_location("stamp_version", ROOT / "packaging" / "stamp_version.py")
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
stamp = _module.stamp


def test_pyproject_and_package_versions_match():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == arcturus.__version__
    assert re.fullmatch(r"\d+\.\d+\.\d+", arcturus.__version__)


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exit_info:
        parse_args(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"ArcturusBot {arcturus.__version__}"


def test_stamp_version(tmp_path):
    init = tmp_path / "__init__.py"
    init.write_text('"""doc"""\n\n__version__ = "0.1.0"\n', encoding="utf-8")
    stamp("2.3.4", init)
    assert '__version__ = "2.3.4"' in init.read_text(encoding="utf-8")
    with pytest.raises(SystemExit):
        stamp("v2.3", init)

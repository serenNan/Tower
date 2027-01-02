"""Launch pytest with a private controller namespace, separate from tested code."""
import importlib.util
import sys
from pathlib import Path

NAMESPACE = '_tower_remote_test_controller_v2'


def main(argv=None):
    package = Path(__file__).resolve().parent
    spec = importlib.util.spec_from_file_location(
        NAMESPACE, package / '__init__.py', submodule_search_locations=[str(package)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[NAMESPACE] = module
    spec.loader.exec_module(module)
    import pytest
    return pytest.main(['-p', NAMESPACE + '.pytest_report',
                        *(sys.argv[1:] if argv is None else argv)])


if __name__ == '__main__':
    raise SystemExit(main())

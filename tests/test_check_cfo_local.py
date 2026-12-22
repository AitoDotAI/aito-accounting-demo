"""The local CFO check refuses any engine but one on this machine: it loads the fixture."""

import pytest

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "check_cfo_local", Path(__file__).resolve().parent.parent / "scripts" / "check_cfo_local.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


@pytest.mark.parametrize("url", ["https://shared.aito.ai/db/aito-accounting-demo",
                                 "http://192.168.1.5:9005", "http://example.com"])
def test_a_non_loopback_engine_is_refused(url):
    with pytest.raises(SystemExit):
        check.refuse_non_loopback(url)


def test_a_loopback_engine_is_accepted():
    check.refuse_non_loopback("http://127.0.0.1:19851")


def test_the_slice_fits_the_free_images_caps():
    # 10,000 rows per table, 50,000 in all. Needs the local fixture.
    try:
        sizes = {name: len(check.slice_rows(name)) for name in check.ORDER}
    except FileNotFoundError:
        pytest.skip("no local fixture")
    assert max(sizes.values()) <= 10_000 and sum(sizes.values()) <= 50_000, sizes

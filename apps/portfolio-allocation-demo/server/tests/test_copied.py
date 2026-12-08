"""The pieces copied unchanged from the MaxCut demo's server stay the same in both, so a fix made to one is made to
the other. Only the name of the setting the passphrase goes in differs."""

import pathlib

APPS = pathlib.Path(__file__).resolve().parents[3]


def test_the_passphrase_code_is_the_maxcut_demos():
    mine = (APPS / "portfolio-allocation-demo" / "server" / "portfolio_allocation_demo" / "passphrase.py").read_text()
    theirs = (APPS / "maxcut-demo" / "server" / "maxcut_demo" / "passphrase.py").read_text()
    assert mine.replace("PORTFOLIO_ALLOCATION_DEMO_", "MAXCUT_DEMO_") == theirs

from simulator import run

import pytest


def test_contract():
    machine = {"states": ["off", "on"], "initial": "off", "accepting": ["on"],
               "transitions": {"off": {"0": "off", "1": "on"},
                               "on": {"0": "on", "1": "off"}}}
    assert run(machine, "") == {"state": "off", "accepted": False}
    assert run(machine, "100") == {"state": "on", "accepted": True}
    assert run(machine, "11") == {"state": "off", "accepted": False}
    with pytest.raises(ValueError):
        run(machine, "02")

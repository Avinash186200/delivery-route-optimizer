import itertools

import pytest

from routeopt.evaluate import Fleet
from routeopt.ga import split
from routeopt.instance import generate, tiny_instance


@pytest.fixture
def tiny():
    return tiny_instance()


@pytest.fixture
def tiny_fleet():
    # Capacity and hours both bind on the tiny instance.
    return Fleet(capacity=10, max_hours=2.5, service_min=5.0)


@pytest.fixture
def inst40():
    return generate(40, seed=7)


@pytest.fixture
def fleet():
    return Fleet()


def _brute_force_km(inst, fleet):
    """Optimal total km for an unlimited fleet: best split over every tour."""
    return min(split(inst, fleet, list(p))[0] for p in itertools.permutations(inst.stores))


@pytest.fixture
def brute_force_km():
    return _brute_force_km

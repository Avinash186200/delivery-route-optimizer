import pytest

from routeopt.evaluate import Fleet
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


"""Architecture: local collection deadlines and rate limits."""
import subprocess
import sys

import pytest

from edital_aberto.pipeline.limits import BatchEnded, Budget, run_batch


def test_batch_stops_starting_attempts_after_four_hours():
    now = [0]
    starts = []
    budget = Budget(clock=lambda: now[0])
    now[0] = 14_399
    budget.request(lambda: starts.append(now[0]))
    now[0] = 14_400
    with pytest.raises(BatchEnded):
        budget.request(lambda: starts.append(now[0]))
    assert starts == [14_399]


def test_four_shared_slots_and_the_listing_interval():
    budget = Budget(seconds=0.02, clock=lambda: 0)
    active = []

    def connect(depth):
        active.append(depth)
        budget.request(lambda: connect(depth + 1), listing=depth == 4)

    with pytest.raises(BatchEnded, match="sem vaga"):
        budget.request(lambda: connect(1))
    assert active == [1, 2, 3, 4]

    now = [0]
    attempts = []
    budget = Budget(clock=lambda: now[0], sleep=lambda delay: now.__setitem__(0, now[0] + delay),
                    listing_limit=2000, listings_used=1998)

    def unavailable():
        attempts.append(now[0])
        raise OSError("503")

    for _ in range(2):
        with pytest.raises(OSError, match="503"):
            budget.request(unavailable, listing=True)
    with pytest.raises(BatchEnded, match="teto"):
        budget.request(unavailable, listing=True)
    assert attempts == [0, 4.5]


def test_batch_supervisor_stops_an_unresponsive_process():
    with pytest.raises(ValueError, match="cinco horas"):
        run_batch([sys.executable, "-c", "pass"], timeout=18_001)
    with pytest.raises(subprocess.TimeoutExpired):
        run_batch([sys.executable, "-c", "from threading import Event; Event().wait()"], timeout=0.15)

"""Run limits independent of PNCP routes."""
import contextlib
import os
import queue
import signal
import subprocess
import threading
import time

WORK_HOURS = 4
TIMEOUT_HOURS = 5
CONNECTIONS = 4


class BatchEnded(RuntimeError):
    pass


class Budget:
    def __init__(self, *, seconds=WORK_HOURS * 3600, clock=time.monotonic,
                 sleep=time.sleep, listing_limit=None, listings_used=0):
        if not 0 < seconds <= WORK_HOURS * 3600:
            raise ValueError("o lote pode admitir trabalho por até quatro horas")
        if listings_used < 0 or (listing_limit is not None and not 0 <= listings_used <= listing_limit):
            raise ValueError("contagem de listagens inválida")
        self._clock, self._sleep = clock, sleep
        self._deadline = clock() + seconds
        self._slots = queue.Queue(CONNECTIONS)
        for i in range(CONNECTIONS):
            self._slots.put(i)
        self._details = [0] * CONNECTIONS
        self._consultation = threading.Lock()
        self._next_listing = 0
        self._listing_limit = listing_limit
        self.listings_used = listings_used

    def remaining(self):
        return max(0, self._deadline - self._clock())

    def _wait_until(self, instant):
        delay = max(0, instant - self._clock())
        if delay >= self.remaining():
            raise BatchEnded("encerre o trabalho e grave o recibo")
        if delay:
            self._sleep(delay)
        if not self.remaining():
            raise BatchEnded("encerre o trabalho e grave o recibo")

    def request(self, call, *, listing=False):
        # A retry consumes another slot in the listing budget.
        try:
            slot = self._slots.get(timeout=self.remaining())
        except queue.Empty as exc:
            raise BatchEnded("sem vaga antes do encerramento") from exc
        try:
            if listing:
                with self._consultation:
                    if self._listing_limit is not None and self.listings_used >= self._listing_limit:
                        raise BatchEnded("teto de listagens atingido")
                    self._wait_until(self._next_listing)
                    self._next_listing = self._clock() + 4.5
                    self.listings_used += 1
            else:
                self._wait_until(self._details[slot])
                self._details[slot] = self._clock() + 1
            return call()
        finally:
            self._slots.put(slot)


def run_batch(command, *, timeout=TIMEOUT_HOURS * 3600):
    if not 0 < timeout <= TIMEOUT_HOURS * 3600:
        raise ValueError("o processo do lote pode rodar por até cinco horas")
    with subprocess.Popen(command, start_new_session=True) as child:
        try:
            return child.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            raise

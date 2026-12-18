"""Limites de uma execução de coleta, sem escolher nem chamar rotas do PNCP."""
import contextlib
import datetime as dt
import os
import queue
import signal
import subprocess
import threading
import time

HORAS_TRABALHO = 4
HORAS_TIMEOUT = 5
CONEXOES = 4


class FimDoLote(RuntimeError):
    pass


def horizonte_propostas(hoje):
    return (hoje + dt.timedelta(days=3 * 366)).strftime("%Y%m%d")


class Orcamento:
    def __init__(self, *, segundos=HORAS_TRABALHO * 3600, relogio=time.monotonic,
                 dormir=time.sleep, teto_listagens=None, listagens_usadas=0):
        if not 0 < segundos <= HORAS_TRABALHO * 3600:
            raise ValueError("o lote pode admitir trabalho por até quatro horas")
        if listagens_usadas < 0 or (teto_listagens is not None and not 0 <= listagens_usadas <= teto_listagens):
            raise ValueError("contagem de listagens inválida")
        self._relogio, self._dormir = relogio, dormir
        self._fim = relogio() + segundos
        self._vagas = queue.Queue(CONEXOES)
        for i in range(CONEXOES):
            self._vagas.put(i)
        self._detalhes = [0] * CONEXOES
        self._consulta = threading.Lock()
        self._proxima_lista = 0
        self._teto = teto_listagens
        self.listagens_usadas = listagens_usadas

    def restante(self):
        return max(0, self._fim - self._relogio())

    def _esperar(self, instante):
        atraso = max(0, instante - self._relogio())
        if atraso >= self.restante():
            raise FimDoLote("encerre o trabalho e grave o recibo")
        if atraso:
            self._dormir(atraso)
        if not self.restante():
            raise FimDoLote("encerre o trabalho e grave o recibo")

    def solicitar(self, chamada, *, listagem=False):
        """Cada chamada é uma única tentativa, inclusive quando repetida após erro."""
        try:
            vaga = self._vagas.get(timeout=self.restante())
        except queue.Empty as exc:
            raise FimDoLote("sem vaga antes do encerramento") from exc
        try:
            if listagem:
                with self._consulta:
                    if self._teto is not None and self.listagens_usadas >= self._teto:
                        raise FimDoLote("teto de listagens atingido")
                    self._esperar(self._proxima_lista)
                    self._proxima_lista = self._relogio() + 4.5
                    self.listagens_usadas += 1
            else:
                self._esperar(self._detalhes[vaga])
                self._detalhes[vaga] = self._relogio() + 1
            return chamada()
        finally:
            self._vagas.put(vaga)


def executar_lote(comando, *, timeout=HORAS_TIMEOUT * 3600):
    if not 0 < timeout <= HORAS_TIMEOUT * 3600:
        raise ValueError("o processo do lote pode rodar por até cinco horas")
    with subprocess.Popen(comando, start_new_session=True) as filho:
        try:
            return filho.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(filho.pid, signal.SIGKILL)
            raise

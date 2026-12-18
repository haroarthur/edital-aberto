"""Limites de coleta definidos na PNR-18 e nos planos PNR-19 e PNR-31."""
import datetime as dt
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from coletor.lotes import FimDoLote, Orcamento, executar_lote, horizonte_propostas  # noqa: E402


def test_horizonte_avanca_sem_o_ano_fixo_do_coletor_anterior():
    assert horizonte_propostas(dt.date(2026, 12, 18)) == "20291220"
    assert horizonte_propostas(dt.date(2029, 12, 18)) == "20321220"


def test_lote_suspende_novas_tentativas_ao_fim_da_quarta_hora():
    agora = [0]
    iniciadas = []
    lote = Orcamento(relogio=lambda: agora[0])
    agora[0] = 14_399
    lote.solicitar(lambda: iniciadas.append(agora[0]))
    agora[0] = 14_400
    with pytest.raises(FimDoLote):
        lote.solicitar(lambda: iniciadas.append(agora[0]))
    assert iniciadas == [14_399]


def test_quatro_conexoes_compartilhadas_e_intervalo_das_listagens():
    lote = Orcamento(segundos=0.02, relogio=lambda: 0)
    ativas = []

    def conectar(n):
        ativas.append(n)
        lote.solicitar(lambda: conectar(n + 1), listagem=n == 4)

    with pytest.raises(FimDoLote, match="sem vaga"):
        lote.solicitar(lambda: conectar(1))
    assert ativas == [1, 2, 3, 4]

    agora = [0]
    tentativas = []
    lote = Orcamento(relogio=lambda: agora[0], dormir=lambda s: agora.__setitem__(0, agora[0] + s),
                     teto_listagens=2000, listagens_usadas=1998)

    def pncp_indisponivel():
        tentativas.append(agora[0])
        raise OSError("503")

    for _ in range(2):
        with pytest.raises(OSError, match="503"):
            lote.solicitar(pncp_indisponivel, listagem=True)
    with pytest.raises(FimDoLote, match="teto"):
        lote.solicitar(pncp_indisponivel, listagem=True)
    assert tentativas == [0, 4.5]


def test_supervisor_encerra_processo_que_nao_devolve_o_controle():
    with pytest.raises(ValueError, match="cinco horas"):
        executar_lote([sys.executable, "-c", "pass"], timeout=18_001)
    with pytest.raises(subprocess.TimeoutExpired):
        executar_lote([sys.executable, "-c", "from threading import Event; Event().wait()"], timeout=0.15)

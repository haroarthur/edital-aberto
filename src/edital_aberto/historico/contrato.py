from collections.abc import Iterable, Iterator
from typing import NotRequired, Protocol, TypedDict


class Lote(TypedDict):
    id: str
    anterior: str | None
    etapa: str
    cursor_anterior: object
    cursor: object
    observado_em: str
    operacoes: list[dict]
    lacunas: NotRequired[list[str]]


class Estado(Protocol):
    def get(self, tabela: str, chave: object): ...
    def put(self, tabela: str, chave: object, valor: object, grupo: str | None = None): ...
    def delete(self, tabela: str, chave: object, grupo: str | None = None): ...
    def iterar(self, tabela: str, grupo: str | None = None) -> Iterator[tuple]: ...
    def items(self, tabela: str, grupo: str | None = None) -> list[tuple]: ...
    def conteudos(self, chaves: Iterable[str]) -> dict: ...

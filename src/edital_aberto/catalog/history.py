"""Adapt relational revisions and provenance to the Portuguese catalog JSON."""
import datetime as dt
import re
from dataclasses import dataclass

from ..model.database import require_schema
from ..model.queries import current, gaps, revisions, snapshots
from ..pncp.identifiers import UFS, read_json, require, source_timestamp, validate_procurement
from .evidence import differences, summarize

KINDS = {"procurement": "compra", "item": "item", "item_result": "resultado", "price_record": "ata",
         "contract": "contrato", "contract_amendment": "termo", "event": "evento", "document": "documento",
         "page_excerpt": "pagina"}
RANK = {"detail": 3, "linked": 2, "reference": 1, "excerpt": 1}


@dataclass(frozen=True)
class Notice:
    id: str
    uf: str
    month: str
    summary: dict


class Snapshot:
    def __init__(self, db, edition=None):
        require_schema(db)
        self.db = db
        self.manifests = dict(snapshots(db))
        require(self.manifests, "nenhuma observação no banco")
        self.edition = edition or next(reversed(self.manifests))
        require(self.edition in self.manifests, "edição não encontrada")
        self.manifest = self.manifests[self.edition]
        self.batch = self.manifest["geracao"]
        self.editions = {m["geracao"]: name for name, m in self.manifests.items()}

    def generation(self, edition):
        require(edition in self.manifests, "edição não encontrada")
        return self.manifests[edition]["geracao"]

    def context(self, before):
        require(before is None or self.generation(before) < self.batch, "a origem deve ser anterior")
        return dict(schema=1, de=before, ate=self.edition, cobertura=self.manifest["cobertura"],
                    lacunas={k: e["lacunas"] for k, e in self.manifest["etapas"].items() if e["lacunas"]})

    def notices(self):
        notices = []
        for row in current(self.db, "procurement", self.batch):
            notice = row["procurement_control"]
            publication = row["dataPublicacaoPncp"] or row["contratacao_dataPublicacaoPncp"] or ""
            try:
                month = dt.date.fromisoformat(publication[:10]).isoformat()[:7]
            except ValueError:
                month = "--"
            uf = row["unidadeOrgao_ufSigla"]
            uf = uf if uf in UFS else "--"
            summary = dict(id=notice, uf=uf, publicacao=publication, revisao=row["revision_id"], objeto=row["objetoCompra"],
                           orgao=row["orgaoEntidade_razaoSocial"], municipio=row["unidadeOrgao_municipioNome"],
                           encerramento=row["dataEncerramentoProposta"], numero_compra=row["numeroCompra"],
                           elegibilidade=None, listada=False, detalhes_pendentes=row["representation"] != "detail")
            notices.append(Notice(notice, uf, month, summary))
        return sorted(notices, key=lambda n: (n.uf, n.month, n.id))

    def comparison(self, notice, before=None):
        validate_procurement(notice)
        context = self.context(before)
        cut = self.generation(before) if before else 0
        rows = list(revisions(self.db, notice, self.batch))
        require(rows, "aviso sem observações no banco")
        preferred = {}
        for row in rows:
            entity, representation = row["entity_id"], row["representation"]
            if entity not in preferred or RANK[representation] > RANK[preferred[entity]]:
                preferred[entity] = representation
        active, records, by_id, changes, purchases, excerpts = {}, [], {}, [], [], []
        for row in rows:
            kind, representation = row["kind"], row["representation"]
            if kind not in KINDS or preferred[row["entity_id"]] != representation:
                continue
            data = read_json(row["source_json"])
            key = record_key(kind, row["scope"], row["source_key"])
            action = "alterada" if row["previous_id"] else "incluida"
            change = "correcao" if row["previous_id"] else "primeira_observacao"
            if kind == "event" and data.get("tipoLogManutencaoNome") == "Retificação":
                change = "retificacao_informada"
            record = dict(edicao=self.editions[row["batch_id"]], tipo=key[0], chave=key, revisao=row["id"],
                          anterior=row["previous_id"], observado_em=row["observed_at"], instante_pncp=source_timestamp(data),
                          fonte=row["url"], sha256=row["content_sha256"], dados=data, acao=action, geracao=row["batch_id"],
                          resposta=dict(id=row["raw_response_id"], origem=row["origin"], sha256=row["raw_sha256"],
                                        caminho=row["json_path"]))
            records.append(record)
            by_id[row["id"]] = record
            if kind == "page_excerpt":
                excerpts.append((row, data))
                record.update(dados=None, acao=data["estado"])
                change = "pagina"
            else:
                active[tuple(key)] = record
            if kind == "procurement":
                purchases.append(dict(id=row["id"], observado_em=row["observed_at"], objeto=data.get("objetoCompra"),
                                      encerramento=data.get("dataEncerramentoProposta"),
                                      orgao=(data.get("orgaoEntidade") or {}).get("razaoSocial"),
                                      municipio=(data.get("unidadeOrgao") or {}).get("municipioNome"),
                                      uf=(data.get("unidadeOrgao") or {}).get("ufSigla")))
            if row["batch_id"] > cut and representation != "reference":
                previous = by_id.get(row["previous_id"])
                changed = list(differences(previous["dados"], data)) if previous and previous["dados"] is not None else []
                changes.append(dict(classe=change, revisao=row["id"], campos=changed))
        pages, pending = pages_for(excerpts, records, active)
        reported, calculated, missing = summarize(active)
        if not any(row["kind"] == "procurement" and row["representation"] == "detail" for row in rows):
            missing.append(dict(motivo="Sem revisão de detalhe da compra. A referência não substitui a compra."))
        if pending:
            missing.append(dict(motivo=f"Documentos sem leitura registrada: {len(pending)}."))
        for row in gaps(self.db, notice, self.batch):
            detail = row["reason"] or (f"HTTP {row['status']}" if row["status"] and row["status"] > 0 else "sem resposta HTTP")
            missing.append(dict(motivo=f"{row['endpoint']}: {row['state']} ({detail})."))
        return dict(contexto=context, dossie=dict(aviso=notice, observado_em=records[-1]["observado_em"],
                    revisao_compra=purchases[-1]["id"] if purchases else None, revisoes=purchases[::-1], registros=records,
                    mudancas=changes, paginas=pages, pendentes=pending, informados=reported, calculados=calculated,
                    lacunas=missing))


def public_locator(locator):
    # Free-text locators can name internal files before the reading is approved.
    return locator if re.fullmatch(r"(?:página|bloco) [1-9][0-9]*", locator) else None


def record_key(kind, scope, key):
    owner = read_json(scope)
    if kind in {"item", "item_result", "contract_amendment", "document"}:
        key = int(key)
    elif kind == "page_excerpt":
        key = public_locator(key)
    owner_path = "/".join(f"{KINDS[part]}:{number}" for part, number in zip(owner[::2], owner[1::2], strict=True))
    return [KINDS[kind], owner_path or "compra", key]


def pages_for(excerpts, records, active):
    pages, covered = {}, set()
    for row, data in excerpts:
        _, number = read_json(row["scope"])
        eligible = [r for r in records if r["geracao"] <= row["batch_id"]]
        document = next((r for r in reversed(eligible) if r["chave"] == ["documento", "compra", number]), None)
        purchase = next((r for r in reversed(eligible) if r["tipo"] == "compra"), None)
        if not document or not purchase:
            continue
        digest = document["revisao"]
        covered.add(digest)
        state = data["estado"]
        if active[tuple(document["chave"])]["revisao"] != digest:
            state = "substituida"
        citation = (digest, purchase["revisao"], data["localizador"], data.get("parte"))
        pages[citation] = dict(documento=number, dono="compra", revisao_documento=digest, revisao_compra=purchase["revisao"],
                               revisao=row["id"], estado=state, leitura=row["content_sha256"],
                               localizador=public_locator(data["localizador"]), sha256_original=data.get("sha256_original"))
    pending = [dict(documento=key[-1], dono=key[1], revisao_documento=r["revisao"]) for key, r in active.items()
               if key[0] == "documento" and r["revisao"] not in covered]
    return list(pages.values()), pending

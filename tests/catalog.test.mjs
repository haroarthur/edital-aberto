// Contrato do catálogo: filtros locais e leitura de uma edição mesmo durante falhas.
import assert from "node:assert/strict";
import {createServer} from "node:http";
import {readFile} from "node:fs/promises";
import {test} from "node:test";
import {join} from "node:path";
import {pathToFileURL} from "node:url";

const raiz = process.env.CATALOG_REPLAY;
assert(raiz, "gere o replay com python tests/test_catalog.py e defina CATALOG_REPLAY");
const site = pathToFileURL(join(raiz, "site-released", "/"));
const {openCatalog, currentOfficialFile, readNotice, readComparison, filterNotices, officialNoticeUrl, readPage, readPartition, readPeriods, readPointer} =
  await import(new URL("data.mjs", site));
const {changeDates, documentLabel, noticeHeading} = await import(new URL("history.mjs", site));
const PINHAO = "13100680000167-1-000011/2026";
const ARACAJU = "13118245000160-1-000029/2026";
const TEXTO = "AVISO DE HOMOLOGAÇÃO CONCORRÊNCIA ELETRÔNICA Nº 8/2026";

async function servidor(t, ler) {
  const server = createServer(ler);
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise(resolve => server.close(resolve)));
  return `http://127.0.0.1:${server.address().port}/`;
}

async function edicao(t, liberado = "released") {
  let modo = "normal", alvo;
  const acessos = [];
  const base = await servidor(t, async (req, res) => {
    const nome = new URL(req.url, "http://localhost").pathname;
    acessos.push(nome);
    if (modo === "sem-rede") return req.socket.destroy();
    if (nome === alvo) {
      if (modo === "ausente") return res.writeHead(404).end();
      if (modo === "limite") return res.writeHead(429, {"Retry-After": "37"}).end();
      if (modo === "revogar") liberado = "withheld";
    }
    for (const estado of ["released", "withheld"]) {
      try {
        const bytes = await readFile(join(raiz, `site-${estado}`, nome));
        if (nome === alvo && modo === "corrompido") bytes[0] = 123 === bytes[0] ? 91 : 123;
        return res.end(bytes);
      } catch (e) { if (e.code !== "ENOENT") throw e; }
    }
    res.writeHead(404).end();
  });
  const site = await servidor(t, async (_req, res) => {
    const ativo = JSON.parse(await readFile(join(raiz, `site-${liberado}`, "atual-catalogo.json")));
    res.end(JSON.stringify({...ativo, base}));
  });
  const url = new URL("atual-catalogo.json", site);
  const p = await readPointer(url);
  const {resumo} = await openCatalog(p);
  const refUF = resumo.regioes.SE.periodos;
  const porMes = await readPeriods(p, refUF, "SE");
  const [ref] = porMes["2026-09"];
  const linhas = await readPartition(p, ref, "SE", "2026-09");
  const falhar = (m, arquivo) => { modo = m; alvo = arquivo && `/${m === "revogar" ? "textos" : "dados"}/${arquivo.sha256}.json`; };
  return {p, url, linhas, refUF, ref, acessos, falhar};
}

test("o exemplo reúne temas diferentes na mesma UF e mês e filtra o arquivo sem novos pedidos", async t => {
  const {linhas, acessos} = await edicao(t);
  const antes = acessos.length;
  const ids = opts => filterNotices(linhas, opts).map(l => l.id).sort();
  assert.deepEqual(ids({termo: "4/2026"}), [
    "11270608000152-1-000007/2026", "13098181000182-1-000160/2026", PINHAO, "13118245000160-1-000028/2026",
  ]);
  assert.deepEqual(ids({termo: "4/2026", municipio: "Pinhao"}), [PINHAO]);
  assert.deepEqual(ids({termo: PINHAO}), [PINHAO]);
  assert.deepEqual(ids({termo: "quadra", limite: "2026-09-30"}), ["13098181000182-1-000160/2026"]);
  assert.deepEqual(ids({termo: "municipio de pinhao"}), [PINHAO]);
  assert.equal(acessos.length, antes);
});

test("o ID completo com CNPJ alfanumérico identifica a compra de Boquim e sua fonte oficial", async t => {
  const {linhas} = await edicao(t);
  const boquim = linhas.find(l => l.municipio === "Boquim");
  const id = boquim.id.replace("11270608000152", "00000000E08G12");
  assert.equal(officialNoticeUrl(id), "https://pncp.gov.br/app/editais/00000000E08G12/2026/7");
  assert.deepEqual(filterNotices([...linhas, {...boquim, id}], {termo: id}).map(l => l.id), [id]);
  for (const invalido of [id.toLowerCase(), id.replace("G12", "GA2"), id.replace("G12", "G1A"),
    id.replace("-1-", "-2-"), id.slice(1), id + "\n", [id]]) {
    assert.throws(() => officialNoticeUrl(invalido), {kind: "invalido"});
  }
});

test("arquivo faltante, alterado ou limitado não vira resultado vazio; a mesma partição recupera", async t => {
  const {p, ref, linhas, falhar} = await edicao(t);
  const carregar = () => readPartition(p, ref, "SE", "2026-09");
  for (const [modo, tipo] of [["ausente", "ausente"], ["corrompido", "invalido"], ["sem-rede", "rede"], ["limite", "limite"]]) {
    falhar(modo, ref);
    await assert.rejects(carregar, e => e.kind === tipo && (modo !== "limite" || e.retryAfter === 37));
  }
  falhar("normal");
  assert.deepEqual(await carregar(), linhas);
});

test("confere a edição de novo se a autorização muda durante a leitura", async t => {
  const {p, url, linhas, falhar} = await edicao(t);
  const detalhe = await readNotice(p, linhas.find(l => l.id === ARACAJU));
  const [registro] = detalhe.paginas;
  assert.equal(await readPage(p, url, ARACAJU, registro), TEXTO);
  assert.equal(currentOfficialFile(ARACAJU, registro.fonte), "https://pncp.gov.br/pncp-api/v1/orgaos/13118245000160/compras/2026/29/arquivos/26");
  assert.equal(currentOfficialFile(PINHAO, registro.fonte), null);
  falhar("revogar", registro.arquivo);
  await assert.rejects(() => readPage(p, url, ARACAJU, registro), {kind: "mudou"});
  const novo = await readPointer(url);
  const {resumo} = await openCatalog(novo);
  const periodosNovos = await readPeriods(novo, resumo.regioes.SE.periodos, "SE");
  const linhasNovas = await readPartition(novo, periodosNovos["2026-09"][0], "SE", "2026-09");
  const [retida] = (await readNotice(novo, linhasNovas.find(l => l.id === ARACAJU))).paginas;
  assert.equal(retida.estado, "retida");
  assert.equal(retida.arquivo, undefined);
});

test("uma referência verificada não autoriza outro aviso nem outra raiz", async t => {
  const {p, url, linhas, falhar} = await edicao(t);
  const linha = linhas.find(l => l.id === ARACAJU);
  const [registro] = (await readNotice(p, linha)).paginas;
  await assert.rejects(() => readNotice(p, {...linha, id: PINHAO}), {kind: "invalido"});
  await assert.rejects(() => readPage(p, url, PINHAO, registro), {kind: "invalido"});
  falhar("revogar", registro.arquivo);
  await assert.rejects(() => readPage(p, url, ARACAJU, registro), {kind: "mudou"});
  const novo = await readPointer(url);
  await openCatalog(novo);
  await assert.rejects(() => readNotice(novo, linha), {kind: "invalido"});
});

test("o rótulo do documento separa o contrato e o termo sem alterar o ano do controle", async () => {
  const fixture = new URL("../examples/sergipe/captures/contract_with_amendments.json", import.meta.url);
  const saved = JSON.parse(await readFile(fixture, "utf8"));
  const term = saved.termos[0].sequencialTermoContrato;
  const document = saved.arquivos_do_primeiro_termo[0].sequencialDocumento;
  const owner = `contrato:${saved.contrato.numeroControlePNCP}/termo:${term}`;
  assert.equal(documentLabel(document, owner), "Documento 1 · contrato 13098736000196-2-000072/2025 · termo 1");
});

test("o cabeçalho e a mudança mostram a observação em Brasília sem deslocar a publicação do PNCP", async t => {
  const {p, linhas} = await edicao(t, "withheld");
  const detalhe = await readNotice(p, linhas.find(l => l.id === ARACAJU));
  const {dossie} = await readComparison(p, detalhe);
  const evento = dossie.registros.find(r => r.tipo === "evento");
  const boquim = await readNotice(p, linhas.find(l => l.municipio === "Boquim"));
  const contrato = (await readComparison(p, boquim)).dossie.registros.find(r => r.tipo === "contrato");
  const hora = "18/12/2026, 09:02 (Brasília)";
  assert.deepEqual([noticeHeading(detalhe), changeDates(evento), changeDates(contrato)], [
    `Edição ${p.manifesto.sha256.slice(0, 12)} · Última observação: ${hora}`,
    `PNCP: 17/09/2026, 10:55 · Observação: ${hora}`,
    "Publicação: 10/12/2026, 08:41 · Observação: 18/12/2026, 09:02 (Brasília)",
  ]);
});

import {formatDay, dateTime, noticeHeading, observationTime, offerComparison} from "./history.mjs";
import {openCatalog, currentOfficialFile, readNotice, filterNotices, officialNoticeUrl, readPage, readPartition, readPeriods, readPointer, POINTER_PATH} from "./data.mjs";

const $ = id => document.getElementById(id);
const url = new URL(POINTER_PATH, location.href);
const numberFormat = new Intl.NumberFormat("pt-BR");
const messages = {
  rede: "Não foi possível acessar os arquivos. Verifique a conexão e tente novamente.",
  ausente: "O arquivo não está disponível nesta edição.",
  invalido: "O arquivo é inválido ou não confere com a edição verificada.",
  suspenso: "A edição está suspensa. As páginas foram ocultadas.",
  mudou: "A edição mudou. Consulte os arquivos da edição mais recente.",
};
const pageStates = {disponivel: "Disponível", pendente: "Extração pendente", ausente: "Página ausente", ilegivel: "Página ilegível",
  substituida: "Revisão substituída", retirada: "Página retirada", retida: "Página não liberada"};
const noticeStates = {elegivel: "Elegível no corte", encerrada: "Prazo encerrado no corte", revogada: "Revogada",
  suspensa: "Suspensa", anulada: "Anulada", futura: "Prazo ainda não aberto", desconhecida: "Elegibilidade desconhecida"};
const gaps = {ids_ambiguos: "IDs ambíguos nas listas", uf_desconhecida_ou_divergente: "UF ausente ou divergente",
  ufs_nao_comparadas: "UFs não comparadas", diferenca_de_listas: "Diferenças entre as listas nacional e estaduais"};
const size = n => n < 1024 ? `${numberFormat.format(n)} B` : `${numberFormat.format(Math.round(n / 1024))} KiB`;
const stateName = uf => uf === "--" ? "UF não informada" : uf;
const monthName = month => month === "--" ? "Sem data de publicação" : month.split("-").reverse().join("/");

let edition, scope = {}, rows = [], visibleRows = 24;
let cycle = 0, selection = 0, reading = 0, checking = false, unavailable = true, pauseUntil = 0;
let pageActive = false;

function element(tag, text, className) {
  const e = document.createElement(tag);
  if (text != null) e.textContent = text;
  if (className) e.className = className;
  return e;
}

function options(id, caption, values) {
  const list = $(id);
  list.replaceChildren(new Option(caption, ""), ...values.map(([v, t]) => new Option(t, v)));
  list.disabled = !values.length;
}

function message(error) {
  if (error?.kind === "limite") pauseUntil = Math.max(pauseUntil, Date.now() + error.retryAfter * 1000);
  if (Date.now() < pauseUntil) return `O provedor limitou o acesso. Aguarde ${Math.ceil((pauseUntil - Date.now()) / 1000)} s antes de tentar novamente.`;
  return messages[error?.kind] ?? messages.invalido;
}

function canRead() { return !unavailable && Date.now() >= pauseUntil && navigator.onLine && !document.hidden; }

function clearPage(reason = "") {
  reading++;
  pageActive = false;
  $("citation").replaceChildren();
  $("page-text").replaceChildren();
  $("page-status").textContent = reason;
  $("page").hidden = !reason;
}

function clearNotice() {
  selection++;
  clearPage();
  $("notice").hidden = true;
  $("notice-context").replaceChildren();
  $("history").replaceChildren();
  $("revisions").replaceChildren();
  $("documents").replaceChildren();
}

function editionStatus(reason = "") {
  $("edition-alert").hidden = !reason;
  $("edition-alert").textContent = reason;
}

function showCoverage({m, p, resumo: summary}) {
  const dates = Object.values(m.etapas).map(e => Date.parse(e.observado_em)).filter(Number.isFinite);
  const cutoff = dates.length ? `${dateTime.format(Math.max(...dates))} (Brasília)` : "data não informada";
  const generated = dateTime.format(Date.parse(p.gerado_em));
  $("edition").textContent = `${numberFormat.format(summary.total)} avisos retidos · Catálogo gerado em ${generated} (Brasília) · Resumo: ${size(p.resumo.bytes)}`;
  const cov = m.cobertura;
  const compared = cov?.ufs ?? [];
  const missing = Object.keys(summary.regioes).filter(uf => uf !== "--" && !compared.includes(uf));
  const data = [`Última observação: ${cutoff}. O acervo não equivale a todas as contratações do PNCP.`,
    cov ? `Última varredura concluída: ${formatDay(cov.corte)}; ${compared.length} de 27 UFs comparadas.` : "Nenhuma varredura concluída na edição."];
  if (missing.length) data.push(`Sem comparação estadual nessa varredura: ${missing.join(", ")}.`);
  data.push(...(cov?.lacunas ?? []).map(l => gaps[l.motivo] ?? l.motivo));
  for (const [stage, e] of Object.entries(m.etapas)) {
    if (e.lacunas?.length) data.push(`Lacunas em ${stage}: ${e.lacunas.join("; ")}.`);
  }
  for (const c of m.cortes_atualizacoes ?? []) {
    data.push(`Atualizações de ${c.etapa} (${c.escopo}): ${formatDay(c.inicio)} a ${formatDay(c.fim)}.`);
  }
  $("gaps").replaceChildren(...data.map(v => element("li", v)));
  $("coverage").hidden = false;
  $("reader-edition").textContent = `Edição: ${p.manifesto.sha256}. ${Object.keys(m.indices ?? {}).length ?
    "O manifesto registra índices; o leitor verifica as versões e a cobertura." : "Esta edição ainda não informa índices no manifesto."}`;
  const ufs = Object.entries(summary.regioes).sort(([a], [b]) => a === "--" ? 1 : b === "--" ? -1 : a.localeCompare(b));
  options("uf", "Escolha a UF", ufs.map(([uf, r]) => [uf, `${stateName(uf)} · ${numberFormat.format(r.total)} avisos` ]));
}

async function sync() {
  if (checking || Date.now() < pauseUntil) return;
  checking = true;
  $("refresh").disabled = true;
  clearPage();
  try {
    const p = await readPointer(url);
    if (edition?.p.key !== p.key) {
      const nextEdition = await openCatalog(p);
      edition = nextEdition;
      clearNotice();
      scope = {};
      options("month", "Escolha o mês", []);
      setParts([]);
      clearSearch("Escolha um recorte para começar.");
      showCoverage(nextEdition);
    }
    unavailable = false;
    editionStatus();
    if (rows.length) render();
  } catch (error) {
    unavailable = true;
    editionStatus(`${message(error)} ${edition ? "Os metadados já carregados podem estar desatualizados." : "Nenhuma edição verificada."}`);
    if (rows.length) render();
  } finally {
    checking = false;
    $("refresh").disabled = false;
  }
}

function clearSearch(status) {
  cycle++;
  clearNotice();
  rows = [];
  $("results").replaceChildren();
  $("more").hidden = true;
  $("search-status").textContent = status;
  for (const id of ["term", "municipality", "deadline"]) $(id).disabled = true;
}

function setParts(refs) {
  $("part-label").hidden = refs.length < 2;
  options("part", "Escolha o arquivo", refs.map((r, i) => [String(i + 1), `${i + 1} de ${refs.length} · ${size(r.bytes)}`]));
  if (refs.length === 1) $("part").value = "1";
}

async function chooseState() {
  const uf = $("uf").value;
  scope = {uf};
  options("month", "Escolha o mês", []);
  setParts([]);
  clearSearch("Escolha um recorte para começar.");
  if (!uf) return;
  const ref = edition.resumo.regioes[uf].periodos;
  if (!ref) {
    $("search-status").textContent = "Nenhum aviso armazenado para esta UF na edição. Isso não confirma ausência no PNCP.";
    return;
  }
  if (!canRead()) {
    $("search-status").textContent = `${message({kind: "rede"})} Verifique a atualização antes de trocar de recorte.`;
    return;
  }
  const run = cycle;
  $("search-status").textContent = "Carregando meses disponíveis…";
  try {
    const values = await readPeriods(edition.p, ref, uf);
    if (run !== cycle) return;
    scope.periodos = values;
    options("month", "Escolha o mês", Object.keys(values).sort().reverse().map(m => [m, monthName(m)]));
    $("search-status").textContent = "Escolha um mês disponível. Meses ausentes não confirmam ausência de avisos.";
  } catch (error) {
    if (run === cycle) $("search-status").textContent = message(error);
  }
}

function chooseMonth() {
  scope.mes = $("month").value;
  scope.refs = scope.periodos?.[scope.mes] ?? [];
  setParts(scope.refs);
  return loadPart();
}

async function loadPart() {
  const ref = scope.refs?.[Number($("part").value) - 1];
  clearSearch(ref ? `Carregando arquivo de ${size(ref.bytes)}…` : "Escolha um mês e, se houver mais de um, um arquivo.");
  if (!ref) return;
  if (!canRead()) {
    $("search-status").textContent = message({kind: "rede"});
    return;
  }
  const run = cycle;
  try {
    const data = await readPartition(edition.p, ref, scope.uf, scope.mes);
    if (run !== cycle) return;
    rows = data;
    scope.ref = ref;
    for (const id of ["term", "municipality", "deadline"]) $(id).disabled = false;
    visibleRows = 24;
    render();
  } catch (error) {
    if (run === cycle) $("search-status").textContent = `${message(error)} Busca incompleta.`;
  }
}

function rowSummary(l) {
  return `${l.orgao ?? "Órgão não informado"} · ${l.municipio ?? "Município não informado"} (${stateName(l.uf)}) · Prazo: ${formatDay(l.encerramento)}`;
}

function render() {
  const matches = filterNotices(rows, {termo: $("term").value, municipio: $("municipality").value, limite: $("deadline").value});
  const partMessage = scope.refs.length > 1 ? ` Arquivo ${$("part").value} de ${scope.refs.length}; outros arquivos não foram pesquisados.` : " Outros recortes não foram pesquisados.";
  $("search-status").textContent = `${numberFormat.format(matches.length)} ${matches.length === 1 ? "resultado" : "resultados"} em ${stateName(scope.uf)} · ${monthName(scope.mes)} · ${size(scope.ref.bytes)}.${partMessage}${unavailable ? " Cópia em memória, possivelmente desatualizada." : ""}`;
  $("results").replaceChildren(...matches.slice(0, visibleRows).map(l => {
    const item = element("li");
    const button = element("button", "Ver histórico", "secondary");
    button.setAttribute("aria-label", `Ver histórico de ${l.id}`);
    button.addEventListener("click", () => showNotice(l));
    item.append(element("p", l.id, "identifier"), element("h3", l.objeto || "Objeto não informado"),
      element("p", rowSummary(l)), element("p", `${noticeStates[l.elegibilidade] ?? "Consulte a situação no PNCP"} · ${l.listada === null ? "Referência da amostra" : l.listada ? "Vista na lista de propostas" : "Fora da última lista comparável"}${l.detalhes_pendentes ? " · Detalhes pendentes" : ""}`, "caption"), button);
    return item;
  }));
  $("more").hidden = matches.length <= visibleRows;
}

async function showNotice(row) {
  clearNotice();
  const run = selection;
  $("notice").hidden = false;
  $("notice-title").textContent = `Aviso ${row.id}`;
  $("notice-title").focus();
  $("notice-summary").replaceChildren(element("p", row.objeto || "Objeto não informado"), element("p", rowSummary(row)));
  $("pncp").href = officialNoticeUrl(row.id);
  if (!row.detalhe || !canRead()) {
    $("notice-status").textContent = !row.detalhe ? "Revisões e páginas ainda não constam da edição." : "Conecte-se e verifique a edição para carregar as revisões.";
    return;
  }
  $("notice-status").textContent = "Carregando revisões…";
  try {
    const d = await readNotice(edition.p, row);
    if (run !== selection) return;
    if (d.contexto) {
      const gaps = Object.values(d.contexto.lacunas).flat();
      const scope = gaps.join(" ") || (d.contexto.cobertura ? "Consulte o recorte da edição." : "Cobertura não confirmada.");
      $("notice-context").append(element("p", noticeHeading(d), "caption"),
        element("p", scope, "caption"));
      offerComparison($("history"), edition.p, d, message);
    }
    if (!d.revisoes.length) {
      $("notice-status").textContent = "Sem revisão de detalhe da compra nesta edição.";
      return;
    }
    $("notice-status").textContent = d.paginas.length ? "Escolha uma revisão e abra uma página disponível." : "Não há páginas extraídas disponíveis.";
    const list = element("select");
    const label = element("label", "Revisão do aviso");
    label.append(list);
    for (const r of d.revisoes) {
      const kind = r.id === row.revisao ? "Atual" : "Histórica";
      list.add(new Option(`${kind} · ${observationTime(r.observado_em, false)} · ${r.id.slice(0, 12)}`, r.id));
    }
    if (row.revisao && d.revisoes.some(r => r.id === row.revisao)) list.value = row.revisao;
    $("revisions").append(label);
    function selectRevision() {
      clearPage();
      if (d.contexto) {
        const revision = d.revisoes.find(r => r.id === list.value);
        $("notice-summary").replaceChildren(element("p", revision.objeto || "Objeto não informado"),
          element("p", rowSummary(revision)));
      }
      const items = d.paginas.filter(p => p.revisao_compra === list.value);
      const ul = element("ul", null, "documents");
      for (const p of items) {
        const li = element("li");
        li.append(element("strong", `Documento ${p.documento}${p.localizador ? ` · ${p.localizador}` : ""}`),
          element("p", `${pageStates[p.estado]} · Revisão ${p.revisao_documento}`, "identifier"));
        if (p.estado === "disponivel") {
          const b = element("button", "Ler página", "secondary");
          b.addEventListener("click", () => showPage(row, p));
          li.append(b);
        }
        ul.append(li);
      }
      if (list.value === row.revisao) for (const p of d.pendentes) ul.append(element("li", `Documento ${p.documento}${p.dono ? ` · ${p.dono}` : ""} · Extração pendente · Revisão ${p.revisao_documento}`));
      $("documents").replaceChildren(ul.children.length ? ul : element("p", "Nenhuma página registrada para esta revisão."));
    }
    list.addEventListener("change", selectRevision);
    selectRevision();
  } catch (error) {
    if (run === selection) $("notice-status").textContent = message(error);
  }
}

async function showPage(row, record) {
  const id = row.id;
  clearPage("Verificando a página e a edição ativa…");
  $("page-title").focus();
  if (!canRead()) {
    clearPage("As páginas exigem uma edição ativa verificada pela rede.");
    return;
  }
  const run = reading;
  try {
    const text = await readPage(edition.p, url, id, record);
    if (run !== reading || !canRead()) return;
    const fields = [["ID PNCP", id], ["Revisão do aviso", record.revisao_compra],
      ["Revisão do documento", record.revisao_documento], ["Local", [record.parte, record.localizador].filter(Boolean).join(" · ")],
      ["SHA-256 do original", record.sha256_original], ["Endereço oficial registrado", record.fonte]];
    const dl = element("dl");
    for (const [name, value] of fields) dl.append(element("dt", name), element("dd", value));
    $("citation").append(dl, element("p", "O PNCP pode substituir o arquivo nesse endereço. O endereço registrado não garante acesso aos bytes desta revisão."));
    const current = record.revisao_compra === row.revisao && currentOfficialFile(id, record.fonte);
    if (current) {
      const link = element("a", "Abrir arquivo atual no PNCP (pode ter mudado)");
      link.href = current;
      link.rel = "noreferrer";
      $("citation").append(link);
    }
    $("page-text").textContent = text;
    $("page-status").textContent = "Texto extraído da revisão indicada, sem cópia do PDF.";
    pageActive = true;
  } catch (error) {
    if (run !== reading) return;
    if (error?.kind === "mudou") {
      await sync();
    } else {
      clearPage(message(error));
      if (error?.kind === "suspenso") {
        unavailable = true;
        editionStatus(messages.suspenso);
        render();
      }
    }
  }
}

$("refresh").addEventListener("click", async () => {
  const previous = edition?.p.key;
  await sync();
  if (!unavailable && !rows.length && previous === edition?.p.key) {
    if ($("part").value) await loadPart();
    else if (!scope.periodos && $("uf").value) await chooseState();
  }
});
$("uf").addEventListener("change", chooseState);
$("month").addEventListener("change", chooseMonth);
$("part").addEventListener("change", loadPart);
for (const id of ["term", "municipality", "deadline"]) $(id).addEventListener("input", () => { visibleRows = 24; render(); });
$("more").addEventListener("click", () => { visibleRows += 24; render(); });
window.addEventListener("offline", () => {
  unavailable = true;
  clearPage();
  editionStatus("Sem conexão. Os metadados já carregados continuam disponíveis; as páginas foram ocultadas.");
  if (rows.length) render();
});
window.addEventListener("online", sync);
window.addEventListener("pagehide", () => clearPage());
window.addEventListener("pageshow", e => { if (e.persisted) sync(); });
document.addEventListener("visibilitychange", () => { if (document.hidden) clearPage(); });
setInterval(async () => {
  if (!pageActive) return;
  const run = reading;
  try {
    const currentState = await readPointer(url);
    if (run === reading && currentState.key !== edition.p.key) await sync();
  } catch (error) {
    if (run === reading) {
      clearPage(message(error));
      unavailable = true;
      editionStatus($("page-status").textContent);
    }
  }
}, 30000);
sync();

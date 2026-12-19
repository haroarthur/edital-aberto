import {readComparison} from "./data.mjs";

const groups = {
  primeira_observacao: "Observados pela primeira vez",
  correcao: "Registros alterados",
  retificacao_informada: "Retificações informadas pelo PNCP",
  retirada: "Retirados",
  retorno: "Observados novamente após retirada",
  pagina: "Leituras de páginas",
  sinal: "Sinais para conferir, sem revisão de detalhe",
  entrada_na_lista: "Entradas na lista de propostas",
  saida_da_lista: "Saídas da lista de propostas",
};

function create(tag, text, className) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (className) el.className = className;
  return el;
}

const local = {dateStyle: "short", timeZone: "America/Sao_Paulo"};
export const dateTime = new Intl.DateTimeFormat("pt-BR", {...local, timeStyle: "short"});
const calendar = new Intl.DateTimeFormat("pt-BR", local);
export const formatDay = s => s?.slice(0, 10).split("-").reverse().join("/") || "não informado";

function sourceDate(iso) {
  const time = iso.split("T")[1];
  return time ? `${formatDay(iso)}, ${time.slice(0, 5)}` : formatDay(iso);
}

export function observationTime(iso, includeTime = true) {
  // A timestamp without an offset already denotes Brasília time, not browser time.
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/.test(iso);
  if (!includeTime) return hasZone ? calendar.format(Date.parse(iso)) : formatDay(iso);
  return `${hasZone ? dateTime.format(Date.parse(iso)) : sourceDate(iso)} (Brasília)`;
}

export function noticeHeading(d) {
  return `Edição ${d.contexto.ate.slice(0, 12)} · Última observação: ${observationTime(d.observado_em)}`;
}

export function changeDates(r) {
  const publication = r.dados?.dataPublicacaoPncp;
  const data = publication || r.instante_pncp;
  const origin = data ? `${publication ? "Publicação" : "PNCP"}: ${sourceDate(data)}` : "Data da fonte não informada";
  return `${origin} · Observação: ${observationTime(r.observado_em)}`;
}

export function documentLabel(number, owner) {
  const scope = owner?.replace(/\/(?=[a-z]+:)/g, " · ").replaceAll(":", " ");
  return `Documento ${number}${scope ? ` · ${scope}` : ""}`;
}

function name(r) {
  const [kind, owner, number] = r.chave;
  const data = r.dados;
  if (r.tipo === "participacao") return r.acao === "saiu" ? "Saiu da lista" : "Entrou na lista";
  if (r.tipo === "sinal_feed") return `Sinal de ${kind} · ${number}`;
  if (kind === "pagina") return `Leitura · ${r.acao}`;
  if (kind === "compra") return "Compra";
  if (kind === "contrato") return `Contrato ${data?.sequencialContrato ?? number}`;
  if (kind === "evento") return `${data?.tipoLogManutencaoNome} · ${data?.categoriaLogManutencaoNome}`;
  if (kind === "termo") return `Termo ${number} · ${data?.numeroTermoContrato ?? "sem rótulo"}`;
  if (kind === "documento") return documentLabel(number, owner);
  if (kind === "resultado") return `Resultado ${number} · ${owner}`;
  return `${kind === "ata" ? "Ata" : "Item"} ${number}`;
}

function value(data, path) {
  if (!path) return data;
  return path.slice(1).split("/").reduce((obj, k) => obj?.[k.replaceAll("~1", "/").replaceAll("~0", "~")], data);
}

function sourceDetails(r, fields = []) {
  const panel = create("details", null, "source");
  panel.append(create("summary", "Ver fonte"));
  const dl = create("dl");
  function row(title, content) {
    dl.append(create("dt", title), create("dd", content));
  }
  row("Registro", JSON.stringify(r.chave));
  if (r.tipo === "documento" && r.dados?.url) row("/url", r.dados.url);
  if (r.tipo === "termo") row("/sequencialTermoContrato", r.chave[2]);
  for (const field of fields.filter(Boolean)) {
    const v = value(r.dados, field);
    row(field, v === undefined ? "Campo ausente" : typeof v === "string" && v ? v : JSON.stringify(v));
  }
  for (const k of ["dataAssinatura", "dataPublicacaoPncp", "dataAtualizacao", "dataAtualizacaoGlobal", "logManutencaoDataInclusao"]) {
    if (r.dados?.[k]) row(k, r.dados[k]);
  }
  row("Observação", r.observado_em);
  row("Fonte", r.fonte);
  row("Edição", r.edicao);
  row("Revisão", r.revisao);
  if (r.sha256) row("SHA-256 do registro", r.sha256);
  if (r.resposta) {
    row("Captura", `${r.resposta.id} · ${r.resposta.origem === "saved" ? "amostra salva" : "resposta HTTP"}`);
    row("Caminho JSON", r.resposta.caminho || "(raiz)");
    row("SHA-256 da captura", r.resposta.sha256);
  }
  panel.append(dl);
  if (r.dados) {
    const whole = create("details");
    whole.append(create("summary", "Registro completo"), create("pre", JSON.stringify(r.dados, null, 2)));
    panel.append(whole);
  }
  return panel;
}

function values(d, registros) {
  const section = create("div", null, "values");
  for (const [title, items] of [["Informado pelo PNCP", d.informados], ["Calculado pelo acervo", d.calculados]]) {
    if (!items.length) continue;
    const column = create("section");
    column.append(create("h3", title));
    for (const v of items) {
      const row = create("div", null, "row");
      row.append(create("span", v.nome), create("strong", v.exibicao));
      column.append(row);
      if (v.regra) {
        const entries = create("details");
        entries.append(create("summary", "Conferir cálculo"), create("p", v.regra));
        for (const entry of v.entradas) {
          const r = registros.get(entry.revisao);
          entries.append(create("p", `${name(r)} · ${value(r.dados, entry.campo)}`), sourceDetails(r, [entry.campo]));
        }
        column.append(entries);
      } else column.append(sourceDetails(registros.get(v.revisao), [v.campo]));
    }
    section.append(column);
  }
  return section;
}

function showComparison(target, {contexto: context, dossie: d, texto: text}) {
  const registros = new Map(d.registros.map(r => [r.revisao, r]));
  const header = create("div", null, "row");
  const download = create("button", context.de ? "Baixar comparação JSON" : "Baixar dossiê JSON", "secondary");
  download.onclick = () => {
    const link = create("a");
    link.href = URL.createObjectURL(new Blob([text], {type: "application/json"}));
    link.download = `${d.aviso.replace("/", "-")}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 0);
  };
  header.append(create("h3", context.de ? "O que mudou" : "Histórico observado"), download);
  const dates = create("details");
  dates.append(create("summary", context.de ? `De ${context.de.slice(0, 12)} até ${context.ate.slice(0, 12)}` : "Edição verificada"));
  if (context.de) dates.append(create("p", `Origem: ${context.de}`, "identifier"));
  dates.append(create("p", `Destino: ${context.ate}`, "identifier"));
  target.replaceChildren(header, dates, create("p", "As datas do PNCP não indicam quando o acervo observou cada registro.", "caption"));
  if (!d.mudancas.length) target.append(create("p", "Nenhuma mudança observada. Pode ter havido alterações entre as consultas."));
  for (const [className, title] of Object.entries(groups)) {
    const items = d.mudancas.filter(m => m.classe === className);
    if (!items.length) continue;
    const block = create("details", null, "group");
    block.open = items.length <= 7;
    block.append(create("summary", `${title} · ${items.length}`));
    for (const m of items) {
      const r = registros.get(m.revisao);
      const item = create("article");
      const row = create("div", null, "row");
      row.append(create("strong", name(r)));
      const reported = d.informados.find(v => v.revisao === m.revisao);
      if (reported) row.append(create("strong", reported.exibicao));
      item.append(row);
      item.append(create("p", changeDates(r), "caption"));
      const fields = m.campos.map(c => c.campo);
      if (reported) fields.push(reported.campo);
      if (m.campos.length) {
        const before = registros.get(r.anterior);
        item.append(create("p", "Antes"), sourceDetails(before, fields), create("p", "Depois"));
      }
      if (className === "retificacao_informada") item.append(create("p", "O evento não mostra o valor anterior nem o posterior."));
      item.append(sourceDetails(r, [...new Set(fields)]));
      block.append(item);
    }
    target.append(block);
  }
  const missing = create("section", null, "gaps");
  missing.append(create("h3", "O que falta"));
  for (const l of d.lacunas) {
    if (l.categoria) continue;
    missing.append(create("p", l.motivo));
    if (registros.has(l.revisao)) missing.append(sourceDetails(registros.get(l.revisao), [l.campo]));
  }
  if (d.lacunas.some(l => l.categoria)) {
    const corrections = create("details");
    corrections.append(create("summary", "Retificações sem valores"));
    for (const l of d.lacunas.filter(l => l.categoria)) corrections.append(create("p", l.motivo), sourceDetails(registros.get(l.revisao), [l.campo]));
    missing.append(corrections);
  }
  missing.append(create("p", "A ausência de um registro não comprova que ele não existe no PNCP."));
  target.append(values(d, registros), missing);
}

export function offerComparison(target, p, detail, message) {
  const button = create("button", detail.contexto.de ? "O que mudou" : "Ver dossiê", "secondary");
  const panel = create("section", null, "comparison");
  panel.hidden = true;
  button.setAttribute("aria-expanded", "false");
  button.onclick = async () => {
    panel.hidden = !panel.hidden;
    if (detail.contexto.de) button.textContent = panel.hidden ? "O que mudou" : "Ocultar comparação";
    button.setAttribute("aria-expanded", String(!panel.hidden));
    if (panel.hidden || panel.querySelector("h3")) return;
    panel.textContent = "Conferindo registros…";
    try { showComparison(panel, await readComparison(p, detail)); }
    catch (error) { panel.textContent = message(error); }
  };
  target.append(button, panel);
}

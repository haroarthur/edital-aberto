import {oferecer} from "./historico.mjs";
import {abrir, arquivoAtualOficial, aviso, filtrar, fonteOficial, pagina, particao, periodos, ponteiro, ponteiroURL} from "./dados.mjs";

const $ = id => document.getElementById(id);
const url = new URL(ponteiroURL, location.href);
const formato = new Intl.NumberFormat("pt-BR");
const horario = new Intl.DateTimeFormat("pt-BR", {dateStyle: "short", timeStyle: "short", timeZone: "America/Sao_Paulo"});
const mensagens = {
  rede: "Não foi possível acessar os arquivos. Verifique a conexão e tente novamente.",
  ausente: "O arquivo não está disponível nesta edição.",
  invalido: "O arquivo é inválido ou não confere com a edição verificada.",
  suspenso: "A edição está suspensa. As páginas foram ocultadas.",
  mudou: "A edição mudou. Consulte os arquivos da edição mais recente.",
};
const estados = {disponivel: "Disponível", pendente: "Extração pendente", ausente: "Página ausente", ilegivel: "Página ilegível",
  substituida: "Revisão substituída", retirada: "Página retirada", retida: "Página não liberada"};
const situacoes = {elegivel: "Elegível no corte", encerrada: "Prazo encerrado no corte", revogada: "Revogada",
  suspensa: "Suspensa", anulada: "Anulada", futura: "Prazo ainda não aberto", desconhecida: "Elegibilidade desconhecida"};
const lacunas = {ids_ambiguos: "IDs ambíguos nas listas", uf_desconhecida_ou_divergente: "UF ausente ou divergente",
  ufs_nao_comparadas: "UFs não comparadas", diferenca_de_listas: "Diferenças entre as listas nacional e estaduais"};
const tamanho = n => n < 1024 ? `${formato.format(n)} B` : `${formato.format(Math.round(n / 1024))} KiB`;
const dia = s => s?.slice(0, 10).split("-").reverse().join("/") || "não informado";
const ufNome = uf => uf === "--" ? "UF não informada" : uf;
const mesNome = mes => mes === "--" ? "Sem data de publicação" : mes.split("-").reverse().join("/");

let edicao, recorte = {}, linhas = [], mostrar = 24;
let ciclo = 0, selecao = 0, leitura = 0, verificando = false, indisponivel = true, pausa = 0;
let paginaAtiva = false;

function elemento(tag, texto, classe) {
  const e = document.createElement(tag);
  if (texto != null) e.textContent = texto;
  if (classe) e.className = classe;
  return e;
}

function opcoes(id, legenda, valores) {
  const lista = $(id);
  lista.replaceChildren(new Option(legenda, ""), ...valores.map(([v, t]) => new Option(t, v)));
  lista.disabled = !valores.length;
}

function mensagem(erro) {
  if (erro?.tipo === "limite") pausa = Math.max(pausa, Date.now() + erro.espera * 1000);
  if (Date.now() < pausa) return `O provedor limitou o acesso. Aguarde ${Math.ceil((pausa - Date.now()) / 1000)} s antes de tentar novamente.`;
  return mensagens[erro?.tipo] ?? mensagens.invalido;
}

function podeLer() { return !indisponivel && Date.now() >= pausa && navigator.onLine && !document.hidden; }

function limparTexto(motivo = "") {
  leitura++;
  paginaAtiva = false;
  $("citacao").replaceChildren();
  $("texto").replaceChildren();
  $("status-pagina").textContent = motivo;
  $("pagina").hidden = !motivo;
}

function limparAviso() {
  selecao++;
  limparTexto();
  $("aviso").hidden = true;
  $("contexto-aviso").replaceChildren();
  $("historico").replaceChildren();
  $("revisoes").replaceChildren();
  $("documentos").replaceChildren();
}

function estadoEdicao(motivo = "") {
  $("aviso-edicao").hidden = !motivo;
  $("aviso-edicao").textContent = motivo;
}

function mostrarCobertura({m, p, resumo}) {
  const datas = Object.values(m.etapas).map(e => Date.parse(e.observado_em)).filter(Number.isFinite);
  const corte = datas.length ? `${horario.format(Math.max(...datas))} (Brasília)` : "data não informada";
  const gerado = horario.format(Date.parse(p.gerado_em));
  $("edicao").textContent = `${formato.format(resumo.total)} avisos retidos · Catálogo gerado em ${gerado} (Brasília) · Resumo: ${tamanho(p.resumo.bytes)}`;
  const cov = m.cobertura;
  const comparadas = cov?.ufs ?? [];
  const ausentes = Object.keys(resumo.regioes).filter(uf => uf !== "--" && !comparadas.includes(uf));
  const dados = [`Última observação: ${corte}. O acervo não equivale a todas as contratações do PNCP.`,
    cov ? `Última varredura concluída: ${dia(cov.corte)}; ${comparadas.length} de 27 UFs comparadas.` : "Nenhuma varredura concluída na edição."];
  if (ausentes.length) dados.push(`Sem comparação estadual nessa varredura: ${ausentes.join(", ")}.`);
  dados.push(...(cov?.lacunas ?? []).map(l => lacunas[l.motivo] ?? l.motivo));
  for (const [etapa, e] of Object.entries(m.etapas)) {
    if (e.lacunas?.length) dados.push(`Lacunas em ${etapa}: ${e.lacunas.join("; ")}.`);
  }
  for (const c of m.cortes_atualizacoes ?? []) {
    dados.push(`Atualizações de ${c.etapa} (${c.escopo}): ${dia(c.inicio)} a ${dia(c.fim)}.`);
  }
  $("lacunas").replaceChildren(...dados.map(v => elemento("li", v)));
  $("cobertura").hidden = false;
  $("edicao-leitor").textContent = `Edição: ${p.manifesto.sha256}. ${Object.keys(m.indices ?? {}).length ?
    "O manifesto registra índices; o leitor verifica as versões e a cobertura." : "Esta edição ainda não informa índices no manifesto."}`;
  const ufs = Object.entries(resumo.regioes).sort(([a], [b]) => a === "--" ? 1 : b === "--" ? -1 : a.localeCompare(b));
  opcoes("uf", "Escolha a UF", ufs.map(([uf, r]) => [uf, `${ufNome(uf)} · ${formato.format(r.total)} avisos` ]));
}

async function sincronizar() {
  if (verificando || Date.now() < pausa) return;
  verificando = true;
  $("atualizar").disabled = true;
  limparTexto();
  try {
    const p = await ponteiro(url);
    if (edicao?.p.chave !== p.chave) {
      const nova = await abrir(p);
      edicao = nova;
      limparAviso();
      recorte = {};
      opcoes("mes", "Escolha o mês", []);
      trocarPartes([]);
      limparBusca("Escolha um recorte para começar.");
      mostrarCobertura(nova);
    }
    indisponivel = false;
    estadoEdicao();
    if (linhas.length) render();
  } catch (erro) {
    indisponivel = true;
    estadoEdicao(`${mensagem(erro)} ${edicao ? "Os metadados já carregados podem estar desatualizados." : "Nenhuma edição verificada."}`);
    if (linhas.length) render();
  } finally {
    verificando = false;
    $("atualizar").disabled = false;
  }
}

function limparBusca(status) {
  ciclo++;
  limparAviso();
  linhas = [];
  $("resultados").replaceChildren();
  $("mais").hidden = true;
  $("status-busca").textContent = status;
  for (const id of ["termo", "municipio", "prazo"]) $(id).disabled = true;
}

function trocarPartes(refs) {
  $("label-parte").hidden = refs.length < 2;
  opcoes("parte", "Escolha o arquivo", refs.map((r, i) => [String(i + 1), `${r.recorte || `${i + 1} de ${refs.length}`} · ${tamanho(r.bytes)}`]));
  if (refs.length === 1) $("parte").value = "1";
}

async function escolherUF() {
  const uf = $("uf").value;
  recorte = {uf};
  opcoes("mes", "Escolha o mês", []);
  trocarPartes([]);
  limparBusca("Escolha um recorte para começar.");
  if (!uf) return;
  const ref = edicao.resumo.regioes[uf].periodos;
  if (!ref) {
    $("status-busca").textContent = "Nenhum aviso armazenado para esta UF na edição. Isso não confirma ausência no PNCP.";
    return;
  }
  if (!podeLer()) {
    $("status-busca").textContent = `${mensagem({tipo: "rede"})} Verifique a atualização antes de trocar de recorte.`;
    return;
  }
  const vez = ciclo;
  $("status-busca").textContent = "Carregando meses disponíveis…";
  try {
    const valores = await periodos(edicao.p, ref, uf);
    if (vez !== ciclo) return;
    recorte.periodos = valores;
    opcoes("mes", "Escolha o mês", Object.keys(valores).sort().reverse().map(m => [m, mesNome(m)]));
    $("status-busca").textContent = "Escolha um mês disponível. Meses ausentes não confirmam ausência de avisos.";
  } catch (erro) {
    if (vez === ciclo) $("status-busca").textContent = mensagem(erro);
  }
}

function escolherMes() {
  recorte.mes = $("mes").value;
  recorte.refs = recorte.periodos?.[recorte.mes] ?? [];
  trocarPartes(recorte.refs);
  return carregarParte();
}

async function carregarParte() {
  const ref = recorte.refs?.[Number($("parte").value) - 1];
  limparBusca(ref ? `Carregando arquivo de ${tamanho(ref.bytes)}…` : "Escolha um mês e, se houver mais de um, um arquivo.");
  if (!ref) return;
  if (!podeLer()) {
    $("status-busca").textContent = mensagem({tipo: "rede"});
    return;
  }
  const vez = ciclo;
  try {
    const dados = await particao(edicao.p, ref, recorte.uf, recorte.mes);
    if (vez !== ciclo) return;
    linhas = dados;
    recorte.ref = ref;
    for (const id of ["termo", "municipio", "prazo"]) $(id).disabled = false;
    mostrar = 24;
    render();
  } catch (erro) {
    if (vez === ciclo) $("status-busca").textContent = `${mensagem(erro)} Busca incompleta.`;
  }
}

function resumoLinha(l) {
  return `${l.orgao ?? "Órgão não informado"} · ${l.municipio ?? "Município não informado"} (${ufNome(l.uf)}) · Prazo: ${dia(l.encerramento)}`;
}

function render() {
  const achadas = filtrar(linhas, {termo: $("termo").value, municipio: $("municipio").value, limite: $("prazo").value});
  const fatia = recorte.refs.length > 1 ? ` Arquivo ${$("parte").value} de ${recorte.refs.length}; outros arquivos não foram pesquisados.` : " Outros recortes não foram pesquisados.";
  $("status-busca").textContent = `${formato.format(achadas.length)} ${achadas.length === 1 ? "resultado" : "resultados"} em ${ufNome(recorte.uf)} · ${mesNome(recorte.mes)} · ${tamanho(recorte.ref.bytes)}.${fatia}${indisponivel ? " Cópia em memória, possivelmente desatualizada." : ""}`;
  $("resultados").replaceChildren(...achadas.slice(0, mostrar).map(l => {
    const item = elemento("li");
    const botao = elemento("button", "Ver histórico", "secundario");
    botao.setAttribute("aria-label", `Ver histórico de ${l.id}`);
    botao.addEventListener("click", () => mostrarAviso(l));
    item.append(elemento("p", l.id, "identificador"), elemento("h3", l.objeto || "Objeto não informado"),
      elemento("p", resumoLinha(l)), elemento("p", `${situacoes[l.elegibilidade] ?? "Consulte a situação no PNCP"} · ${l.listada === null ? "Referência da amostra" : l.listada ? "Vista na lista de propostas" : "Fora da última lista comparável"}${l.detalhes_pendentes ? " · Detalhes pendentes" : ""}`, "rotulo"), botao);
    return item;
  }));
  $("mais").hidden = achadas.length <= mostrar;
}

async function mostrarAviso(linha) {
  limparAviso();
  const vez = selecao;
  $("aviso").hidden = false;
  $("titulo-aviso").textContent = `Aviso ${linha.id}`;
  $("titulo-aviso").focus();
  $("resumo-aviso").replaceChildren(elemento("p", linha.objeto || "Objeto não informado"), elemento("p", resumoLinha(linha)));
  $("pncp").href = fonteOficial(linha.id);
  if (!linha.detalhe || !podeLer()) {
    $("status-aviso").textContent = !linha.detalhe ? "Revisões e páginas ainda não constam da edição." : "Conecte-se e verifique a edição para carregar as revisões.";
    return;
  }
  $("status-aviso").textContent = "Carregando revisões…";
  try {
    const d = await aviso(edicao.p, linha);
    if (vez !== selecao) return;
    if (d.contexto) {
      const lacunas = Object.values(d.contexto.lacunas).flat();
      const escopo = lacunas.join(" ") || (d.contexto.cobertura ? "Consulte o recorte da edição." : "Cobertura não confirmada.");
      $("contexto-aviso").append(elemento("p", `Edição ${d.contexto.ate.slice(0, 12)} · Última observação: ${d.observado_em}`, "rotulo"),
        elemento("p", escopo, "rotulo"));
      oferecer($("historico"), edicao.p, d, mensagem);
    }
    if (!d.revisoes.length) {
      $("status-aviso").textContent = "Sem revisão de detalhe da compra nesta edição.";
      return;
    }
    $("status-aviso").textContent = d.paginas.length ? "Escolha uma revisão e abra uma página disponível." : "Não há páginas extraídas disponíveis.";
    const lista = elemento("select");
    const label = elemento("label", "Revisão do aviso");
    label.append(lista);
    d.revisoes.forEach(r => lista.add(new Option(`${r.id === linha.revisao ? "Atual" : "Histórica"} · ${dia(r.observado_em)} · ${r.id.slice(0, 12)}`, r.id)));
    if (linha.revisao && d.revisoes.some(r => r.id === linha.revisao)) lista.value = linha.revisao;
    $("revisoes").append(label);
    function revisar() {
      limparTexto();
      if (d.contexto) {
        const revisao = d.revisoes.find(r => r.id === lista.value);
        $("resumo-aviso").replaceChildren(elemento("p", revisao.objeto || "Objeto não informado"),
          elemento("p", resumoLinha(revisao)));
      }
      const itens = d.paginas.filter(p => p.revisao_compra === lista.value);
      const ul = elemento("ul", null, "documentos");
      for (const p of itens) {
        const li = elemento("li");
        li.append(elemento("strong", `Documento ${p.documento}${p.localizador ? ` · ${p.localizador}` : ""}`),
          elemento("p", `${estados[p.estado]} · Revisão ${p.revisao_documento}`, "identificador"));
        if (p.estado === "disponivel") {
          const b = elemento("button", "Ler página", "secundario");
          b.addEventListener("click", () => mostrarPagina(linha, p));
          li.append(b);
        }
        ul.append(li);
      }
      if (lista.value === linha.revisao) for (const p of d.pendentes) ul.append(elemento("li", `Documento ${p.documento}${p.dono ? ` · ${p.dono}` : ""} · Extração pendente · Revisão ${p.revisao_documento}`));
      $("documentos").replaceChildren(ul.children.length ? ul : elemento("p", "Nenhuma página registrada para esta revisão."));
    }
    lista.addEventListener("change", revisar);
    revisar();
  } catch (erro) {
    if (vez === selecao) $("status-aviso").textContent = mensagem(erro);
  }
}

async function mostrarPagina(linha, registro) {
  const id = linha.id;
  limparTexto("Verificando a página e a edição ativa…");
  $("titulo-pagina").focus();
  if (!podeLer()) {
    limparTexto("As páginas exigem uma edição ativa verificada pela rede.");
    return;
  }
  const vez = leitura;
  try {
    const texto = await pagina(edicao.p, url, id, registro);
    if (vez !== leitura || !podeLer()) return;
    const campos = [["ID PNCP", id], ["Revisão do aviso", registro.revisao_compra],
      ["Revisão do documento", registro.revisao_documento], ["Local", [registro.parte, registro.localizador].filter(Boolean).join(" · ")],
      ["SHA-256 do original", registro.sha256_original], ["Endereço oficial registrado", registro.fonte]];
    const dl = elemento("dl");
    for (const [nome, valor] of campos) dl.append(elemento("dt", nome), elemento("dd", valor));
    $("citacao").append(dl, elemento("p", "O PNCP pode substituir o arquivo nesse endereço. O endereço registrado não garante acesso aos bytes desta revisão."));
    const atual = registro.revisao_compra === linha.revisao && arquivoAtualOficial(id, registro.fonte);
    if (atual) {
      const link = elemento("a", "Abrir arquivo atual no PNCP (pode ter mudado)");
      link.href = atual;
      link.rel = "noreferrer";
      $("citacao").append(link);
    }
    $("texto").textContent = texto;
    $("status-pagina").textContent = "Texto extraído da revisão indicada, sem cópia do PDF.";
    paginaAtiva = true;
  } catch (erro) {
    if (vez !== leitura) return;
    if (erro?.tipo === "mudou") {
      await sincronizar();
    } else {
      limparTexto(mensagem(erro));
      if (erro?.tipo === "suspenso") {
        indisponivel = true;
        estadoEdicao(mensagens.suspenso);
        render();
      }
    }
  }
}

$("atualizar").addEventListener("click", async () => {
  const anterior = edicao?.p.chave;
  await sincronizar();
  if (!indisponivel && !linhas.length && anterior === edicao?.p.chave) {
    if ($("parte").value) await carregarParte();
    else if (!recorte.periodos && $("uf").value) await escolherUF();
  }
});
$("uf").addEventListener("change", escolherUF);
$("mes").addEventListener("change", escolherMes);
$("parte").addEventListener("change", carregarParte);
for (const id of ["termo", "municipio", "prazo"]) $(id).addEventListener("input", () => { mostrar = 24; render(); });
$("mais").addEventListener("click", () => { mostrar += 24; render(); });
window.addEventListener("offline", () => {
  indisponivel = true;
  limparTexto();
  estadoEdicao("Sem conexão. Os metadados já carregados continuam disponíveis; as páginas foram ocultadas.");
  if (linhas.length) render();
});
window.addEventListener("online", sincronizar);
window.addEventListener("pagehide", () => limparTexto());
window.addEventListener("pageshow", e => { if (e.persisted) sincronizar(); });
document.addEventListener("visibilitychange", () => { if (document.hidden) limparTexto(); });
setInterval(async () => {
  if (!paginaAtiva) return;
  const vez = leitura;
  try {
    const corrente = await ponteiro(url);
    if (vez === leitura && corrente.chave !== edicao.p.chave) await sincronizar();
  } catch (erro) {
    if (vez === leitura) {
      limparTexto(mensagem(erro));
      indisponivel = true;
      estadoEdicao($("status-pagina").textContent);
    }
  }
}, 30000);
sincronizar();

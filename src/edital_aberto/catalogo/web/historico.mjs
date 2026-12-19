import {comparacao} from "./dados.mjs";

const grupos = {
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

function criar(tag, texto, classe) {
  const el = document.createElement(tag);
  if (texto != null) el.textContent = texto;
  if (classe) el.className = classe;
  return el;
}

const local = {dateStyle: "short", timeZone: "America/Sao_Paulo"};
export const horario = new Intl.DateTimeFormat("pt-BR", {...local, timeStyle: "short"});
const calendario = new Intl.DateTimeFormat("pt-BR", local);
export const dia = s => s?.slice(0, 10).split("-").reverse().join("/") || "não informado";

function dataFonte(iso) {
  const hora = iso.split("T")[1];
  return hora ? `${dia(iso)}, ${hora.slice(0, 5)}` : dia(iso);
}

export function observacao(iso, comHora = true) {
  // Sem fuso, o acervo já usa Brasília. Date.parse usaria o fuso do navegador.
  const temFuso = /(?:Z|[+-]\d{2}:?\d{2})$/.test(iso);
  if (!comHora) return temFuso ? calendario.format(Date.parse(iso)) : dia(iso);
  return `${temFuso ? horario.format(Date.parse(iso)) : dataFonte(iso)} (Brasília)`;
}

export function identificacao(d) {
  return `Edição ${d.contexto.ate.slice(0, 12)} · Última observação: ${observacao(d.observado_em)}`;
}

export function datasMudanca(r) {
  const publicacao = r.dados?.dataPublicacaoPncp;
  const data = publicacao || r.instante_pncp;
  const origem = data ? `${publicacao ? "Publicação" : "PNCP"}: ${dataFonte(data)}` : "Data da fonte não informada";
  return `${origem} · Observação: ${observacao(r.observado_em)}`;
}

function nome(r) {
  const [tipo, dono, numero] = r.chave;
  const dados = r.dados;
  if (r.tipo === "participacao") return r.acao === "saiu" ? "Saiu da lista" : "Entrou na lista";
  if (r.tipo === "sinal_feed") return `Sinal de ${tipo} · ${numero}`;
  if (tipo === "pagina") return `Leitura · ${r.acao}`;
  if (tipo === "compra") return "Compra";
  if (tipo === "contrato") return `Contrato ${dados?.sequencialContrato ?? numero}`;
  if (tipo === "evento") return `${dados?.tipoLogManutencaoNome} · ${dados?.categoriaLogManutencaoNome}`;
  if (tipo === "termo") return `Termo ${numero} · ${dados?.numeroTermoContrato ?? "sem rótulo"}`;
  if (tipo === "documento") return `Documento ${numero} · ${dono.replace(":", " ")}`;
  if (tipo === "resultado") return `Resultado ${numero} · ${dono}`;
  return `${tipo === "ata" ? "Ata" : "Item"} ${numero}`;
}

function valor(dados, caminho) {
  if (!caminho) return dados;
  return caminho.slice(1).split("/").reduce((obj, k) => obj?.[k.replaceAll("~1", "/").replaceAll("~0", "~")], dados);
}

function fonte(r, campos = []) {
  const painel = criar("details", null, "fonte");
  painel.append(criar("summary", "Ver fonte"));
  const dl = criar("dl");
  function linha(titulo, conteudo) {
    dl.append(criar("dt", titulo), criar("dd", conteudo));
  }
  linha("Registro", JSON.stringify(r.chave));
  if (r.tipo === "documento" && r.dados?.url) linha("/url", r.dados.url);
  if (r.tipo === "termo") linha("/sequencialTermoContrato", r.chave[2]);
  for (const campo of campos.filter(Boolean)) {
    const v = valor(r.dados, campo);
    linha(campo, v === undefined ? "Campo ausente" : typeof v === "string" && v ? v : JSON.stringify(v));
  }
  for (const k of ["dataAssinatura", "dataPublicacaoPncp", "dataAtualizacao", "dataAtualizacaoGlobal", "logManutencaoDataInclusao"]) {
    if (r.dados?.[k]) linha(k, r.dados[k]);
  }
  linha("Observação", r.observado_em);
  linha("Fonte", r.fonte);
  linha("Edição", r.edicao);
  linha("Revisão", r.revisao);
  if (r.sha256) linha("SHA-256 do registro", r.sha256);
  painel.append(dl);
  if (r.dados) {
    const inteiro = criar("details");
    inteiro.append(criar("summary", "Registro completo"), criar("pre", JSON.stringify(r.dados, null, 2)));
    painel.append(inteiro);
  }
  return painel;
}

function valores(d, registros) {
  const quadro = criar("div", null, "valores");
  for (const [titulo, itens] of [["Informado pelo PNCP", d.informados], ["Calculado pelo acervo", d.calculados]]) {
    if (!itens.length) continue;
    const coluna = criar("section");
    coluna.append(criar("h3", titulo));
    for (const v of itens) {
      const linha = criar("div", null, "linha");
      linha.append(criar("span", v.nome), criar("strong", v.exibicao));
      coluna.append(linha);
      if (v.regra) {
        const entradas = criar("details");
        entradas.append(criar("summary", "Conferir cálculo"), criar("p", v.regra));
        for (const entrada of v.entradas) {
          const r = registros.get(entrada.revisao);
          entradas.append(criar("p", `${nome(r)} · ${valor(r.dados, entrada.campo)}`), fonte(r, [entrada.campo]));
        }
        coluna.append(entradas);
      } else coluna.append(fonte(registros.get(v.revisao), [v.campo]));
    }
    quadro.append(coluna);
  }
  return quadro;
}

function mostrar(alvo, {contexto, dossie: d, texto}) {
  const registros = new Map(d.registros.map(r => [r.revisao, r]));
  const cabecalho = criar("div", null, "linha");
  const baixar = criar("button", contexto.de ? "Baixar comparação JSON" : "Baixar dossiê JSON", "secundario");
  baixar.onclick = () => {
    const link = criar("a");
    link.href = URL.createObjectURL(new Blob([texto], {type: "application/json"}));
    link.download = `${d.aviso.replace("/", "-")}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 0);
  };
  cabecalho.append(criar("h3", contexto.de ? "O que mudou" : "Histórico observado"), baixar);
  const datas = criar("details");
  datas.append(criar("summary", contexto.de ? `De ${contexto.de.slice(0, 12)} até ${contexto.ate.slice(0, 12)}` : "Edição verificada"));
  if (contexto.de) datas.append(criar("p", `Origem: ${contexto.de}`, "identificador"));
  datas.append(criar("p", `Destino: ${contexto.ate}`, "identificador"));
  alvo.replaceChildren(cabecalho, datas, criar("p", "As datas do PNCP não indicam quando o acervo observou cada registro.", "rotulo"));
  if (!d.mudancas.length) alvo.append(criar("p", "Nenhuma mudança observada. Pode ter havido alterações entre as consultas."));
  for (const [classe, titulo] of Object.entries(grupos)) {
    const itens = d.mudancas.filter(m => m.classe === classe);
    if (!itens.length) continue;
    const bloco = criar("details", null, "grupo");
    bloco.open = itens.length <= 7;
    bloco.append(criar("summary", `${titulo} · ${itens.length}`));
    for (const m of itens) {
      const r = registros.get(m.revisao);
      const item = criar("article");
      const linha = criar("div", null, "linha");
      linha.append(criar("strong", nome(r)));
      const informado = d.informados.find(v => v.revisao === m.revisao);
      if (informado) linha.append(criar("strong", informado.exibicao));
      item.append(linha);
      item.append(criar("p", datasMudanca(r), "rotulo"));
      const campos = m.campos.map(c => c.campo);
      if (informado) campos.push(informado.campo);
      if (m.campos.length) {
        const antes = registros.get(r.anterior);
        item.append(criar("p", "Antes"), fonte(antes, campos), criar("p", "Depois"));
      }
      if (classe === "retificacao_informada") item.append(criar("p", "O evento não mostra o valor anterior nem o posterior."));
      item.append(fonte(r, [...new Set(campos)]));
      bloco.append(item);
    }
    alvo.append(bloco);
  }
  const faltas = criar("section", null, "faltas");
  faltas.append(criar("h3", "O que falta"));
  for (const l of d.lacunas) {
    if (l.categoria) continue;
    faltas.append(criar("p", l.motivo));
    if (registros.has(l.revisao)) faltas.append(fonte(registros.get(l.revisao), [l.campo]));
  }
  if (d.lacunas.some(l => l.categoria)) {
    const correcoes = criar("details");
    correcoes.append(criar("summary", "Retificações sem valores"));
    for (const l of d.lacunas.filter(l => l.categoria)) correcoes.append(criar("p", l.motivo), fonte(registros.get(l.revisao), [l.campo]));
    faltas.append(correcoes);
  }
  faltas.append(criar("p", "A ausência de um registro não comprova que ele não existe no PNCP."));
  alvo.append(valores(d, registros), faltas);
}

export function oferecer(alvo, p, detalhe, mensagem) {
  const botao = criar("button", detalhe.contexto.de ? "O que mudou" : "Ver dossiê", "secundario");
  const painel = criar("section", null, "comparacao");
  painel.hidden = true;
  botao.setAttribute("aria-expanded", "false");
  botao.onclick = async () => {
    painel.hidden = !painel.hidden;
    if (detalhe.contexto.de) botao.textContent = painel.hidden ? "O que mudou" : "Ocultar comparação";
    botao.setAttribute("aria-expanded", String(!painel.hidden));
    if (painel.hidden || painel.querySelector("h3")) return;
    painel.textContent = "Conferindo registros…";
    try { mostrar(painel, await comparacao(p, detalhe)); }
    catch (erro) { painel.textContent = mensagem(erro); }
  };
  alvo.append(botao, painel);
}

import {AVISO} from "./identidade.mjs";

const SHA = /^[a-f0-9]{64}$/;
const controle = id => typeof id === "string" && AVISO.exec(id);
const LIMITE = 512 * 1024;
export const ponteiroURL = "atual-catalogo.json";

export class Falha extends Error {
  constructor(tipo, espera = null) {
    super(tipo);
    this.tipo = tipo;
    this.espera = espera;
  }
}

export function exigir(condicao) {
  if (!condicao) throw new Falha("invalido");
}

function referencia(ref) {
  exigir(ref && SHA.test(ref.sha256) && Number.isInteger(ref.bytes) && ref.bytes > 0 && ref.bytes <= LIMITE);
}

async function ler(url, limite) {
  let resposta;
  try {
    resposta = await fetch(url, {cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer",
      signal: AbortSignal.timeout(8000)});
  } catch {
    throw new Falha("rede");
  }
  if (resposta.status === 429) {
    const valor = resposta.headers.get("Retry-After");
    const segundos = valor && (/^\d+$/.test(valor) ? Number(valor) : (Date.parse(valor) - Date.now()) / 1000);
    throw new Falha("limite", Math.max(1, Math.ceil(segundos || 60)));
  }
  if (resposta.status === 404 || resposta.status === 410) throw new Falha("ausente");
  if (!resposta.ok) throw new Falha("rede");
  exigir(resposta.body);
  const leitor = resposta.body.getReader();
  const bytes = new Uint8Array(limite);
  let total = 0;
  try {
    for (;;) {
      const {done, value} = await leitor.read();
      if (done) break;
      if (total + value.length > limite) {
        await leitor.cancel();
        throw new Falha("invalido");
      }
      bytes.set(value, total);
      total += value.length;
    }
  } catch (erro) {
    throw erro instanceof Falha ? erro : new Falha("rede");
  }
  return bytes.subarray(0, total);
}

function json(bytes) {
  try {
    return JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(bytes));
  } catch {
    throw new Falha("invalido");
  }
}

export async function ponteiro(url) {
  const consulta = new URL(url);
  consulta.searchParams.set("v", crypto.randomUUID());
  const valor = json(await ler(consulta, 4096));
  exigir([1, 2].includes(valor?.schema));
  if (valor.suspenso === true) throw new Falha("suspenso");
  exigir(Number.isFinite(Date.parse(valor.gerado_em)));
  referencia(valor.manifesto);
  referencia(valor.resumo);
  let base;
  try { base = new URL(valor.base, url); } catch { throw new Falha("invalido"); }
  exigir((base.protocol === "https:" || (base.protocol === "http:" && ["127.0.0.1", "localhost"].includes(base.hostname))) &&
    base.pathname.endsWith("/") && !base.username && !base.password && !base.search && !base.hash);
  return {...valor, base: base.href, chave: `${valor.manifesto.sha256}:${valor.resumo.sha256}:${base.href}`};
}

async function bytesVerificados(p, ref, pasta = "dados") {
  referencia(ref);
  const bytes = await ler(new URL(`${pasta}/${ref.sha256}.json`, p.base), ref.bytes);
  const sha = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  exigir(bytes.length === ref.bytes && Array.from(sha, b => b.toString(16).padStart(2, "0")).join("") === ref.sha256);
  return bytes;
}

async function textoObjeto(p, ref) {
  const bytes = await bytesVerificados(p, ref);
  if (!ref.fragmentado) return new TextDecoder("utf-8", {fatal: true}).decode(bytes);
  const indice = json(bytes);
  exigir(indice?.schema === 2 && Array.isArray(indice.partes) && indice.partes.length);
  const trechos = [];
  for (const parte of indice.partes) {
    const trecho = json(await bytesVerificados(p, parte));
    exigir(typeof trecho === "string");
    trechos.push(trecho);
  }
  return trechos.join("");
}

export async function arquivo(p, ref) {
  try { return JSON.parse(await textoObjeto(p, ref)); }
  catch (e) { throw e instanceof Falha ? e : new Falha("invalido"); }
}

// Uma referência só vale no ramo em que o leitor a verificou.
const vinculos = new WeakMap();
const raizes = new WeakMap();
function vincular(p, ref, escopo) {
  vinculos.set(ref, {raiz: p.chave, escopo});
}
function conferir(p, ref, escopo) {
  const origem = vinculos.get(ref);
  exigir(origem?.raiz === p.chave && origem.escopo === escopo);
}

export async function abrir(p) {
  const [m, resumo] = await Promise.all([arquivo(p, p.manifesto), arquivo(p, p.resumo)]);
  exigir(m?.schema === 1 && Number.isInteger(m.geracao) && m.etapas && m.dados && resumo?.schema === p.schema &&
    resumo.edicao === p.manifesto.sha256 && resumo.regioes && typeof resumo.regioes === "object" && Number.isInteger(resumo.total));
  if (p.schema === 2) {
    const c = resumo.contexto;
    exigir(c?.schema === 1 && c.ate === p.manifesto.sha256 && (c.de === null || (SHA.test(c.de) && c.de !== c.ate)) &&
      Array.isArray(resumo.permissoes));
    for (const ref of resumo.permissoes) {
      referencia(ref);
      exigir(controle(ref.inicio) && controle(ref.fim) && ref.inicio <= ref.fim);
    }
    raizes.set(p, resumo);
  }
  let total = 0;
  for (const [uf, r] of Object.entries(resumo.regioes)) {
    exigir(/^(?:[A-Z]{2}|--)$/.test(uf) && r && Number.isInteger(r.total) && r.total >= 0);
    if (r.total) { referencia(r.periodos); vincular(p, r.periodos, uf); }
    else exigir(r.periodos === null);
    total += r.total;
  }
  exigir(total === resumo.total);
  return {p, m, resumo};
}

export async function periodos(p, ref, uf) {
  conferir(p, ref, uf);
  const dado = await arquivo(p, ref);
  exigir((p.schema === 1 ? dado?.edicao === p.manifesto.sha256 : dado?.schema === 2) && dado.uf === uf && dado.periodos && typeof dado.periodos === "object");
  for (const [mes, refs] of Object.entries(dado.periodos)) {
    exigir(/^(?:\d{4}-(?:0[1-9]|1[0-2])|--)$/.test(mes) && Array.isArray(refs) && refs.length > 0);
    for (const ref of refs) { referencia(ref); vincular(p, ref, `${uf}/${mes}`); }
  }
  return dado.periodos;
}

export async function particao(p, ref, uf, mes) {
  conferir(p, ref, `${uf}/${mes}`);
  const dado = await arquivo(p, ref);
  exigir((p.schema === 1 ? dado?.edicao === p.manifesto.sha256 : dado?.schema === 2 && dado.uf === uf && dado.mes === mes) &&
    Array.isArray(dado.linhas) && dado.linhas.length === ref.linhas &&
    dado.linhas.length <= 500 && dado.linhas.every(l => l && controle(l.id) && l.uf === uf &&
      typeof l.publicacao === "string" && (mes === "--" || l.publicacao.startsWith(`${mes}-`))));
  exigir(new Set(dado.linhas.map(l => l.id)).size === dado.linhas.length);
  for (const l of dado.linhas) if (l.detalhe) vincular(p, l.detalhe, l.id);
  return dado.linhas;
}

export async function aviso(p, linha) {
  conferir(p, linha.detalhe, linha.id);
  const d = await arquivo(p, linha.detalhe);
  exigir((p.schema === 1 ? d?.edicao === p.manifesto.sha256 : d?.schema === 2) && d.aviso === linha.id && Array.isArray(d.revisoes) &&
    Array.isArray(d.paginas) && Array.isArray(d.pendentes));
  if (p.schema === 2) {
    referencia(d.evidencia);
    vincular(p, d.evidencia, linha.id);
    d.contexto = raizes.get(p).contexto;
    exigir(d.paginas.every(item => item.estado !== "disponivel" && !item.arquivo));
    if (d.paginas.some(item => item.estado === "retida")) {
      for (const ref of raizes.get(p).permissoes) {
        if (linha.id < ref.inicio || linha.id > ref.fim) continue;
        const lote = await arquivo(p, ref);
        exigir(lote?.schema === 2 && lote.edicao === p.manifesto.sha256 && lote.linhas?.length === ref.linhas);
        for (const liberada of lote.linhas.filter(l => l.aviso === linha.id)) {
          const item = d.paginas.find(i => i.revisao_compra === liberada.revisao_compra &&
            i.revisao_documento === liberada.revisao_documento && i.leitura === liberada.leitura);
          exigir(item?.estado === "retida");
          Object.assign(item, liberada, {estado: "disponivel"});
        }
      }
    }
  }
  for (const item of d.paginas) {
    exigir(item && SHA.test(item.revisao_documento) && d.revisoes.some(r => r.id === item.revisao_compra) &&
      ["disponivel", "pendente", "ausente", "ilegivel", "substituida", "retirada", "retida"].includes(item.estado));
    if (item.estado === "disponivel") {
      referencia(item.arquivo);
      vincular(p, item, linha.id);
      exigir(SHA.test(item.leitura) && SHA.test(item.sha256_original) && typeof item.localizador === "string" &&
        typeof item.parte === "string" && typeof item.fonte === "string");
    } else exigir(!item.arquivo);
  }
  return d;
}

export async function pagina(p, url, id, registro) {
  conferir(p, registro, id);
  exigir(registro.estado === "disponivel");
  if ((await ponteiro(url)).chave !== p.chave) throw new Falha("mudou");
  const d = p.schema === 1 ? await arquivo(p, registro.arquivo) : json(await bytesVerificados(p, registro.arquivo, "textos"));
  if (p.schema === 2) exigir(d.revisao_documento === registro.revisao_documento && d.revisao_compra === registro.revisao_compra);
  if ((await ponteiro(url)).chave !== p.chave) throw new Falha("mudou");
  exigir(d?.edicao === p.manifesto.sha256 && d.aviso === id && d.leitura === registro.leitura && typeof d.texto === "string");
  return d.texto;
}

export async function comparacao(p, detalhe) {
  conferir(p, detalhe.evidencia, detalhe.aviso);
  const bruto = await textoObjeto(p, detalhe.evidencia);
  const dossie = JSON.parse(bruto, (chave, v, ctx) => typeof v === "number" && ctx?.source ? ctx.source : v);
  exigir(dossie?.aviso === detalhe.aviso && Array.isArray(dossie.registros) && Array.isArray(dossie.mudancas));
  const contexto = raizes.get(p).contexto;
  // Preserva os decimais e inteiros do arquivo sem convertê-los em Number no download.
  const texto = `{"contexto":${JSON.stringify(contexto)},"dossie":${bruto}}\n`;
  return {contexto, dossie, texto};
}

const normalizar = v => String(v ?? "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();

export function filtrar(linhas, {termo = "", municipio = "", limite = ""} = {}) {
  const q = normalizar(termo);
  const id = controle(String(termo ?? "").trim());
  const cidade = normalizar(municipio);
  const numero = /^(\d+)\s*\/\s*(\d{4})$/.exec(q);
  const semZeros = s => s.replace(/^0+(?=\d)/, "");
  return linhas.filter(l => (!limite || (l.encerramento && l.encerramento.slice(0, 10) <= limite)) &&
    normalizar(l.municipio).includes(cidade) && (!q || (id ? l.id === id[0] : numero ?
      semZeros(String(l.numero_compra)) === semZeros(numero[1]) && l.id.endsWith(`/${numero[2]}`) :
      [l.objeto, l.orgao, l.municipio, l.id].some(campo => normalizar(campo).includes(q)))));
}

export function fonteOficial(id) {
  const partes = controle(id);
  exigir(partes);
  const [, cnpj, seq, ano] = partes;
  return `https://pncp.gov.br/app/editais/${cnpj}/${ano}/${Number(seq)}`;
}

export function arquivoAtualOficial(id, fonte) {
  const [cnpj, ano, seq] = new URL(fonteOficial(id)).pathname.split("/").slice(3);
  const prefixo = `https://pncp.gov.br/pncp-api/v1/orgaos/${cnpj}/compras/${ano}/${seq}/arquivos/`;
  return fonte.startsWith(prefixo) && /^\d+$/.test(fonte.slice(prefixo.length)) ? fonte : null;
}

const SHA = /^[a-f0-9]{64}$/;
const ID = /^\d{14}-1-\d{6}\/\d{4}$/;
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
  exigir(valor?.schema === 1);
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

export async function arquivo(p, ref) {
  referencia(ref);
  const bytes = await ler(new URL(`dados/${ref.sha256}.json`, p.base), ref.bytes);
  const sha = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  exigir(bytes.length === ref.bytes && Array.from(sha, b => b.toString(16).padStart(2, "0")).join("") === ref.sha256);
  return json(bytes);
}

export async function abrir(p) {
  const [m, resumo] = await Promise.all([arquivo(p, p.manifesto), arquivo(p, p.resumo)]);
  exigir(m?.schema === 1 && Number.isInteger(m.geracao) && m.etapas && m.dados && resumo?.schema === 1 &&
    resumo.edicao === p.manifesto.sha256 && resumo.regioes && typeof resumo.regioes === "object" && Number.isInteger(resumo.total));
  let total = 0;
  for (const [uf, r] of Object.entries(resumo.regioes)) {
    exigir(/^(?:[A-Z]{2}|--)$/.test(uf) && r && Number.isInteger(r.total) && r.total >= 0);
    if (r.total) referencia(r.periodos);
    else exigir(r.periodos === null);
    total += r.total;
  }
  exigir(total === resumo.total);
  return {p, m, resumo};
}

export async function periodos(p, ref, uf) {
  const dado = await arquivo(p, ref);
  exigir(dado?.edicao === p.manifesto.sha256 && dado.uf === uf && dado.periodos && typeof dado.periodos === "object");
  for (const [mes, refs] of Object.entries(dado.periodos)) {
    exigir(/^(?:\d{4}-(?:0[1-9]|1[0-2])|--)$/.test(mes) && Array.isArray(refs) && refs.length > 0);
    for (const ref of refs) referencia(ref);
  }
  return dado.periodos;
}

export async function particao(p, ref, uf, mes) {
  const dado = await arquivo(p, ref);
  exigir(dado?.edicao === p.manifesto.sha256 && Array.isArray(dado.linhas) && dado.linhas.length === ref.linhas &&
    dado.linhas.length <= 500 && dado.linhas.every(l => l && ID.test(l.id) && l.uf === uf &&
      typeof l.publicacao === "string" && (mes === "--" || l.publicacao.startsWith(`${mes}-`))));
  exigir(new Set(dado.linhas.map(l => l.id)).size === dado.linhas.length);
  return dado.linhas;
}

export async function aviso(p, linha) {
  const d = await arquivo(p, linha.detalhe);
  exigir(d?.edicao === p.manifesto.sha256 && d.aviso === linha.id && Array.isArray(d.revisoes) &&
    Array.isArray(d.paginas) && Array.isArray(d.pendentes));
  for (const item of d.paginas) {
    exigir(item && SHA.test(item.revisao_documento) && d.revisoes.some(r => r.id === item.revisao_compra) &&
      ["disponivel", "pendente", "ausente", "ilegivel", "substituida", "retirada", "retida"].includes(item.estado));
    if (item.estado === "disponivel") {
      referencia(item.arquivo);
      exigir(SHA.test(item.leitura) && SHA.test(item.sha256_original) && typeof item.localizador === "string" &&
        typeof item.parte === "string" && typeof item.fonte === "string");
    } else exigir(!item.arquivo);
  }
  return d;
}

export async function pagina(p, url, id, registro) {
  exigir(registro.estado === "disponivel");
  if ((await ponteiro(url)).chave !== p.chave) throw new Falha("mudou");
  const d = await arquivo(p, registro.arquivo);
  if ((await ponteiro(url)).chave !== p.chave) throw new Falha("mudou");
  exigir(d?.edicao === p.manifesto.sha256 && d.aviso === id && d.leitura === registro.leitura && typeof d.texto === "string");
  return d.texto;
}

const normalizar = v => String(v ?? "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();

export function filtrar(linhas, {termo = "", municipio = "", limite = ""} = {}) {
  const q = normalizar(termo);
  const cidade = normalizar(municipio);
  const numero = /^(\d+)\s*\/\s*(\d{4})$/.exec(q);
  const semZeros = s => s.replace(/^0+(?=\d)/, "");
  return linhas.filter(l => (!limite || (l.encerramento && l.encerramento.slice(0, 10) <= limite)) &&
    normalizar(l.municipio).includes(cidade) && (!q || (ID.test(q) ? l.id === q : numero ?
      semZeros(String(l.numero_compra)) === semZeros(numero[1]) && l.id.endsWith(`/${numero[2]}`) :
      [l.objeto, l.orgao, l.municipio, l.id].some(campo => normalizar(campo).includes(q)))));
}

export function fonteOficial(id) {
  exigir(ID.test(id));
  const [cnpj, , resto] = id.split("-");
  const [seq, ano] = resto.split("/");
  return `https://pncp.gov.br/app/editais/${cnpj}/${ano}/${Number(seq)}`;
}

export function arquivoAtualOficial(id, fonte) {
  const [cnpj, ano, seq] = new URL(fonteOficial(id)).pathname.split("/").slice(3);
  const prefixo = `https://pncp.gov.br/pncp-api/v1/orgaos/${cnpj}/compras/${ano}/${seq}/arquivos/`;
  return fonte.startsWith(prefixo) && /^\d+$/.test(fonte.slice(prefixo.length)) ? fonte : null;
}

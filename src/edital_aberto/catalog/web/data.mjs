import {PROCUREMENT_CONTROL} from "./identifiers.mjs";

const SHA = /^[a-f0-9]{64}$/;
const control = id => typeof id === "string" && PROCUREMENT_CONTROL.exec(id);
const BYTE_LIMIT = 512 * 1024;
export const POINTER_PATH = "atual-catalogo.json";

export class CatalogError extends Error {
  constructor(kind, retryAfter = null) {
    super(kind);
    this.kind = kind;
    this.retryAfter = retryAfter;
  }
}

export function requireValue(condition) {
  if (!condition) throw new CatalogError("invalido");
}

function requireReference(ref) {
  requireValue(ref && SHA.test(ref.sha256) && Number.isInteger(ref.bytes) && ref.bytes > 0 && ref.bytes <= BYTE_LIMIT);
}

async function readBytes(url, limit) {
  let response;
  try {
    response = await fetch(url, {cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer",
      signal: AbortSignal.timeout(8000)});
  } catch {
    throw new CatalogError("rede");
  }
  if (response.status === 429) {
    const retryHeader = response.headers.get("Retry-After");
    const seconds = retryHeader && (/^\d+$/.test(retryHeader) ? Number(retryHeader) : (Date.parse(retryHeader) - Date.now()) / 1000);
    throw new CatalogError("limite", Math.max(1, Math.ceil(seconds || 60)));
  }
  if (response.status === 404 || response.status === 410) throw new CatalogError("ausente");
  if (!response.ok) throw new CatalogError("rede");
  requireValue(response.body);
  const reader = response.body.getReader();
  const bytes = new Uint8Array(limit);
  let total = 0;
  try {
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      if (total + value.length > limit) {
        await reader.cancel();
        throw new CatalogError("invalido");
      }
      bytes.set(value, total);
      total += value.length;
    }
  } catch (error) {
    throw error instanceof CatalogError ? error : new CatalogError("rede");
  }
  return bytes.subarray(0, total);
}

function json(bytes) {
  try {
    return JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(bytes));
  } catch {
    throw new CatalogError("invalido");
  }
}

export async function readPointer(url) {
  const requestUrl = new URL(url);
  requestUrl.searchParams.set("v", crypto.randomUUID());
  const value = json(await readBytes(requestUrl, 4096));
  requireValue([1, 2].includes(value?.schema));
  if (value.suspenso === true) throw new CatalogError("suspenso");
  requireValue(Number.isFinite(Date.parse(value.gerado_em)));
  requireReference(value.manifesto);
  requireReference(value.resumo);
  let base;
  try { base = new URL(value.base, url); } catch { throw new CatalogError("invalido"); }
  requireValue((base.protocol === "https:" || (base.protocol === "http:" && ["127.0.0.1", "localhost"].includes(base.hostname))) &&
    base.pathname.endsWith("/") && !base.username && !base.password && !base.search && !base.hash);
  return {...value, base: base.href, key: `${value.manifesto.sha256}:${value.resumo.sha256}:${base.href}`};
}

async function verifiedBytes(p, ref, folder = "dados") {
  requireReference(ref);
  const bytes = await readBytes(new URL(`${folder}/${ref.sha256}.json`, p.base), ref.bytes);
  const sha = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  requireValue(bytes.length === ref.bytes && Array.from(sha, b => b.toString(16).padStart(2, "0")).join("") === ref.sha256);
  return bytes;
}

async function objectText(p, ref) {
  const bytes = await verifiedBytes(p, ref);
  if (!ref.fragmentado) return new TextDecoder("utf-8", {fatal: true}).decode(bytes);
  const index = json(bytes);
  requireValue(index?.schema === 2 && Array.isArray(index.partes) && index.partes.length);
  const fragments = [];
  for (const part of index.partes) {
    const fragment = json(await verifiedBytes(p, part));
    requireValue(typeof fragment === "string");
    fragments.push(fragment);
  }
  return fragments.join("");
}

export async function readObject(p, ref) {
  try { return JSON.parse(await objectText(p, ref)); }
  catch (e) { throw e instanceof CatalogError ? e : new CatalogError("invalido"); }
}

// A reference is valid only inside the scope that verified it.
const scopes = new WeakMap();
const roots = new WeakMap();
function bindScope(p, ref, scope) {
  scopes.set(ref, {raiz: p.key, escopo: scope});
}
function requireScope(p, ref, scope) {
  const origin = scopes.get(ref);
  requireValue(origin?.raiz === p.key && origin.escopo === scope);
}

export async function openCatalog(p) {
  const [m, summary] = await Promise.all([readObject(p, p.manifesto), readObject(p, p.resumo)]);
  requireValue(m?.schema === 1 && Number.isInteger(m.geracao) && m.etapas && m.dados && summary?.schema === p.schema &&
    summary.edicao === p.manifesto.sha256 && summary.regioes && typeof summary.regioes === "object" && Number.isInteger(summary.total));
  if (p.schema === 2) {
    const c = summary.contexto;
    requireValue(c?.schema === 1 && c.ate === p.manifesto.sha256 && (c.de === null || (SHA.test(c.de) && c.de !== c.ate)) &&
      Array.isArray(summary.permissoes));
    for (const ref of summary.permissoes) {
      requireReference(ref);
      requireValue(control(ref.inicio) && control(ref.fim) && ref.inicio <= ref.fim);
    }
    roots.set(p, summary);
  }
  let total = 0;
  for (const [uf, r] of Object.entries(summary.regioes)) {
    requireValue(/^(?:[A-Z]{2}|--)$/.test(uf) && r && Number.isInteger(r.total) && r.total >= 0);
    if (r.total) { requireReference(r.periodos); bindScope(p, r.periodos, uf); }
    else requireValue(r.periodos === null);
    total += r.total;
  }
  requireValue(total === summary.total);
  return {p, m, resumo: summary};
}

export async function readPeriods(p, ref, uf) {
  requireScope(p, ref, uf);
  const data = await readObject(p, ref);
  requireValue((p.schema === 1 ? data?.edicao === p.manifesto.sha256 : data?.schema === 2) && data.uf === uf && data.periodos && typeof data.periodos === "object");
  for (const [month, refs] of Object.entries(data.periodos)) {
    requireValue(/^(?:\d{4}-(?:0[1-9]|1[0-2])|--)$/.test(month) && Array.isArray(refs) && refs.length > 0);
    for (const ref of refs) { requireReference(ref); bindScope(p, ref, `${uf}/${month}`); }
  }
  return data.periodos;
}

export async function readPartition(p, ref, uf, month) {
  requireScope(p, ref, `${uf}/${month}`);
  const data = await readObject(p, ref);
  requireValue((p.schema === 1 ? data?.edicao === p.manifesto.sha256 : data?.schema === 2 && data.uf === uf && data.mes === month) &&
    Array.isArray(data.linhas) && data.linhas.length === ref.linhas &&
    data.linhas.length <= 500 && data.linhas.every(l => l && control(l.id) && l.uf === uf &&
      typeof l.publicacao === "string" && (month === "--" || l.publicacao.startsWith(`${month}-`))));
  requireValue(new Set(data.linhas.map(l => l.id)).size === data.linhas.length);
  for (const l of data.linhas) if (l.detalhe) bindScope(p, l.detalhe, l.id);
  return data.linhas;
}

export async function readNotice(p, row) {
  requireScope(p, row.detalhe, row.id);
  const d = await readObject(p, row.detalhe);
  requireValue((p.schema === 1 ? d?.edicao === p.manifesto.sha256 : d?.schema === 2) && d.aviso === row.id && Array.isArray(d.revisoes) &&
    Array.isArray(d.paginas) && Array.isArray(d.pendentes));
  if (p.schema === 2) {
    requireReference(d.evidencia);
    bindScope(p, d.evidencia, row.id);
    d.contexto = roots.get(p).contexto;
    requireValue(d.paginas.every(item => item.estado !== "disponivel" && !item.arquivo));
    if (d.paginas.some(item => item.estado === "retida")) {
      for (const ref of roots.get(p).permissoes) {
        if (row.id < ref.inicio || row.id > ref.fim) continue;
        const batch = await readObject(p, ref);
        requireValue(batch?.schema === 2 && batch.edicao === p.manifesto.sha256 && batch.linhas?.length === ref.linhas);
        for (const released of batch.linhas.filter(l => l.aviso === row.id)) {
          const item = d.paginas.find(i => i.revisao_compra === released.revisao_compra &&
            i.revisao_documento === released.revisao_documento && i.leitura === released.leitura);
          requireValue(item?.estado === "retida");
          Object.assign(item, released, {estado: "disponivel"});
        }
      }
    }
  }
  for (const item of d.paginas) {
    requireValue(item && SHA.test(item.revisao_documento) && d.revisoes.some(r => r.id === item.revisao_compra) &&
      ["disponivel", "pendente", "ausente", "ilegivel", "substituida", "retirada", "retida"].includes(item.estado));
    if (item.estado === "disponivel") {
      requireReference(item.arquivo);
      bindScope(p, item, row.id);
      requireValue(SHA.test(item.leitura) && SHA.test(item.sha256_original) && typeof item.localizador === "string" &&
        typeof item.parte === "string" && typeof item.fonte === "string");
    } else requireValue(!item.arquivo);
  }
  return d;
}

export async function readPage(p, url, id, record) {
  requireScope(p, record, id);
  requireValue(record.estado === "disponivel");
  if ((await readPointer(url)).key !== p.key) throw new CatalogError("mudou");
  const d = p.schema === 1 ? await readObject(p, record.arquivo) : json(await verifiedBytes(p, record.arquivo, "textos"));
  if (p.schema === 2) requireValue(d.revisao_documento === record.revisao_documento && d.revisao_compra === record.revisao_compra);
  if ((await readPointer(url)).key !== p.key) throw new CatalogError("mudou");
  requireValue(d?.edicao === p.manifesto.sha256 && d.aviso === id && d.leitura === record.leitura && typeof d.texto === "string");
  return d.texto;
}

export async function readComparison(p, detail) {
  requireScope(p, detail.evidencia, detail.aviso);
  const raw = await objectText(p, detail.evidencia);
  const dossier = JSON.parse(raw, (key, v, ctx) => typeof v === "number" && ctx?.source ? ctx.source : v);
  requireValue(dossier?.aviso === detail.aviso && Array.isArray(dossier.registros) && Array.isArray(dossier.mudancas));
  const context = roots.get(p).contexto;
  // Preserve the exact decimals and integers in the download instead of converting them to Number.
  const text = `{"contexto":${JSON.stringify(context)},"dossie":${raw}}\n`;
  return {contexto: context, dossie: dossier, texto: text};
}

const normalize = v => String(v ?? "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();

export function filterNotices(rows, {termo: term = "", municipio: municipality = "", limite: limit = ""} = {}) {
  const q = normalize(term);
  const id = control(String(term ?? "").trim());
  const city = normalize(municipality);
  const number = /^(\d+)\s*\/\s*(\d{4})$/.exec(q);
  const stripLeadingZeros = s => s.replace(/^0+(?=\d)/, "");
  return rows.filter(l => (!limit || (l.encerramento && l.encerramento.slice(0, 10) <= limit)) &&
    normalize(l.municipio).includes(city) && (!q || (id ? l.id === id[0] : number ?
      stripLeadingZeros(String(l.numero_compra)) === stripLeadingZeros(number[1]) && l.id.endsWith(`/${number[2]}`) :
      [l.objeto, l.orgao, l.municipio, l.id].some(field => normalize(field).includes(q)))));
}

export function officialNoticeUrl(id) {
  const parts = control(id);
  requireValue(parts);
  const [, cnpj, sequence, year] = parts;
  return `https://pncp.gov.br/app/editais/${cnpj}/${year}/${Number(sequence)}`;
}

export function currentOfficialFile(id, source) {
  const [cnpj, year, sequence] = new URL(officialNoticeUrl(id)).pathname.split("/").slice(3);
  const prefix = `https://pncp.gov.br/pncp-api/v1/orgaos/${cnpj}/compras/${year}/${sequence}/arquivos/`;
  return source.startsWith(prefix) && /^\d+$/.test(source.slice(prefix.length)) ? source : null;
}

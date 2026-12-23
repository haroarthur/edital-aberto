// Installs the bundle and asks it questions with Anthropic's bundle tool and MCP client, without Claude Desktop.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { once } from 'node:events';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, readFile, readdir, rm, stat } from 'node:fs/promises';
import { createServer } from 'node:https';
import { homedir, tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { performance } from 'node:perf_hooks';
import { getMcpConfigForManifest, unpackExtension, validateManifest } from '@anthropic-ai/mcpb';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

const [bundle, fixture] = process.argv.slice(2).map((path) => resolve(path));
const windows = process.platform === 'win32';
const kept = join(windows ? process.env.LOCALAPPDATA : join(homedir(), 'Library/Caches'), 'edital-aberto');
const control = '11270608000152-1-000007/2026';
const elapsed = (start) => Math.round(performance.now() - start);

const filesIn = async (folder) => (await readdir(folder, { recursive: true, withFileTypes: true }))
  .filter((item) => item.isFile()).map((item) => join(item.parentPath, item.name));

function memory(pid) {
  return windows
    ? Number(execFileSync('powershell.exe', ['-NoProfile', '-Command', `(Get-Process -Id ${pid}).PeakWorkingSet64`]))
    : 1024 * Number(execFileSync('ps', ['-o', 'rss=', '-p', String(pid)]));
}

const root = await mkdtemp(join(tmpdir(), 'mcp-proof-'));
const installed = join(root, 'extension');
const emptyPath = join(root, 'empty-path');
await mkdir(emptyPath);

async function session(source, ask, env = {}) {
  const { command, args } = await getMcpConfigForManifest({
    manifest, extensionPath: installed, systemDirs: {}, userConfig: { acervo: source, estados: 'SE' }, pathSeparator: windows ? '\\' : '/',
  });
  const client = new Client({ name: 'hosted-proof', version: '1' });
  const transport = new StdioClientTransport({ command, args, env: { PATH: emptyPath, ...env } });
  const start = performance.now();
  await client.connect(transport);
  try {
    const connectMs = elapsed(start);
    return { connectMs, ...await ask(client, start), memoryBytes: memory(transport.pid) };
  } finally {
    await client.close();
  }
}

async function tender(client, start) {
  const { isError, content, structuredContent } = await client.callTool({ name: 'get_tender', arguments: { control } });
  assert(!isError, content[0].text);
  assert.equal(structuredContent.enderecoPNCP, 'https://pncp.gov.br/app/editais/11270608000152/2026/7');
  assert.match(structuredContent.objetoCompra, /fornecimento de medicamentos/);
  return { firstAnswerMs: elapsed(start) };
}

const report = { platform: process.platform, arch: process.arch, bundleBytes: (await stat(bundle)).size };
let start = performance.now();
assert(await unpackExtension({ mcpbPath: bundle, outputDir: installed, silent: true }), 'the bundle did not unpack');
report.unpackMs = elapsed(start);
report.installedBytes = (await Promise.all((await filesIn(installed)).map(async (path) => (await stat(path)).size)))
  .reduce((sum, size) => sum + size);
assert(validateManifest(join(installed, 'manifest.json')), 'the manifest is not valid');
const manifest = JSON.parse(await readFile(join(installed, 'manifest.json'), 'utf8'));

report.folder = await session(fixture, async (client, start) => {
  const answered = await tender(client, start);
  const { tools } = await client.listTools();
  assert.deepEqual(tools.map(({ name }) => name), ['search', 'get_tender', 'list_changes', 'query']);
  const { first_day: since } = JSON.parse(await readFile(join(fixture, 'catalog.json'), 'utf8'));
  for (const [name, args] of [['search', { words: 'medicamentos' }], ['list_changes', { since }],
    ['query', { sql: 'SELECT count(*) AS n FROM purchase' }]]) {
    const { isError, content } = await client.callTool({ name, arguments: args });
    assert(!isError, `${name}: ${content[0].text}`);
  }
  return { ...answered, tools: tools.length };
});

// This public address has no catalog. The refusal to answer comes after the computer's own certificates accept it.
report.publicHttps = await session('https://raw.githubusercontent.com/python/cpython/main', async (client) => {
  const { isError, content: [{ text }] } = await client.callTool({ name: 'search', arguments: { words: 'medicamentos' } });
  assert(isError && text === 'não foi possível ler do acervo: catalog.json', text);
  return { said: text };
});

assert(!existsSync(kept), `${kept} already exists, so this run cannot tell what the bundle keeps`);
const key = join(root, 'key.pem');
const cert = join(root, 'cert.pem');
execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=localhost', '-keyout', key,
  '-out', cert, '-addext', 'subjectAltName=DNS:localhost', '-addext', 'keyUsage=critical,digitalSignature,keyCertSign'], { stdio: 'pipe' });
let requested = [];
const host = createServer({ key: await readFile(key), cert: await readFile(cert) }, async ({ url }, reply) => {
  requested.push(url);
  reply.end(await readFile(join(fixture, url)).catch(() => reply.writeHead(404) && ''));
});
host.listen(0, 'localhost');
await once(host, 'listening');
try {
  for (const name of ['firstDownload', 'nextSession']) {
    requested = [];
    report[name] = await session(`https://localhost:${host.address().port}`, tender, { SSL_CERT_FILE: cert });
    report[name].requested = requested;
  }
  assert(report.firstDownload.requested.length > 1);
  assert.deepEqual(report.nextSession.requested, ['/catalog.json']);
  report.keptFiles = (await filesIn(kept)).length;
  assert.equal(report.keptFiles, report.firstDownload.requested.length - 1);
} finally {
  host.close();
  await rm(kept, { recursive: true, force: true });
  await rm(root, { recursive: true, force: true });
}
console.log(JSON.stringify(report, null, 2));

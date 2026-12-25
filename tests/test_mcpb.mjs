// Verify the cross-platform MCPB 0.4 uv bundle on macOS (Apple silicon / Intel) and Windows with no system Python on PATH.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { once } from 'node:events';
import { existsSync } from 'node:fs';
import { chmod, copyFile, mkdir, mkdtemp, readFile, readdir, rm, stat } from 'node:fs/promises';
import { createServer } from 'node:https';
import { tmpdir } from 'node:os';
import { basename, join, resolve } from 'node:path';
import { performance } from 'node:perf_hooks';
import { getMcpConfigForManifest, unpackExtension, validateManifest } from '@anthropic-ai/mcpb';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

const [bundle, fixture] = process.argv.slice(2).map((path) => resolve(path));
const windows = process.platform === 'win32';
const control = '11270608000152-1-000007/2026';
const elapsed = (start) => Math.round(performance.now() - start);

const filesIn = async (folder) => existsSync(folder)
  ? (await readdir(folder, { recursive: true, withFileTypes: true }))
      .filter((item) => item.isFile()).map((item) => join(item.parentPath, item.name))
  : [];

const treeBytes = async (folder) => (await Promise.all((await filesIn(folder)).map(async (path) => (await stat(path)).size)))
  .reduce((sum, size) => sum + size, 0);

function locateUv() {
  if (windows) {
    return execFileSync('where.exe', ['uv.exe'], { encoding: 'utf8' }).trim().split(/\r?\n/)[0].trim();
  }
  return execFileSync('which', ['uv'], { encoding: 'utf8' }).trim();
}

function memory(pid) {
  if (windows) {
    const script = [
      `$root = ${pid}`,
      '$all = Get-CimInstance Win32_Process',
      '$pids = [System.Collections.Generic.HashSet[int]]::new()',
      '$null = $pids.Add($root)',
      '$changed = $true',
      'while ($changed) { $changed = $false; foreach ($p in $all) { if ($pids.Contains([int]$p.ParentProcessId) -and $pids.Add([int]$p.ProcessId)) { $changed = $true } } }',
      '$sum = 0; foreach ($id in $pids) { $proc = Get-Process -Id $id -ErrorAction SilentlyContinue; if ($proc) { $sum += $proc.PeakWorkingSet64 } }',
      'Write-Output $sum',
    ].join('; ');
    return Number(execFileSync('powershell.exe', ['-NoProfile', '-Command', script], { encoding: 'utf8' }).trim());
  }
  const rows = execFileSync('ps', ['-eo', 'pid=,ppid=,rss='], { encoding: 'utf8' })
    .trim().split('\n').map((line) => line.trim().split(/\s+/).map(Number));
  const pids = new Set([pid]);
  let changed = true;
  while (changed) {
    changed = false;
    for (const [id, ppid] of rows) {
      if (pids.has(ppid) && !pids.has(id)) {
        pids.add(id);
        changed = true;
      }
    }
  }
  return rows.filter(([id]) => pids.has(id)).reduce((sum, [, , rss]) => sum + 1024 * rss, 0);
}

const root = await mkdtemp(join(tmpdir(), 'mcpb-uv-proof-'));
const installed = join(root, 'extension');
const uvOnlyBin = join(root, 'uv-bin');
const uvCache = join(root, 'uv-cache');
const uvPython = join(root, 'uv-python');
const fakeHome = join(root, 'home');
const fakeLocalAppData = join(fakeHome, 'AppData', 'Local');
const kept = join(windows ? fakeLocalAppData : join(fakeHome, 'Library', 'Caches'), 'edital-aberto');
await mkdir(uvOnlyBin);
await mkdir(fakeLocalAppData, { recursive: true });

const uvSource = locateUv();
const uvCopy = join(uvOnlyBin, basename(uvSource));
await copyFile(uvSource, uvCopy);
if (!windows) await chmod(uvCopy, 0o755);

const baseEnv = {
  PATH: uvOnlyBin,
  UV_PYTHON_PREFERENCE: 'only-managed',
  UV_CACHE_DIR: uvCache,
  UV_PYTHON_INSTALL_DIR: uvPython,
  UV_NO_CONFIG: '1',
  ...(windows
    ? {
        ...Object.fromEntries(['SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'APPDATA', 'TEMP', 'TMP']
          .filter((k) => process.env[k]).map((k) => [k, process.env[k]])),
        LOCALAPPDATA: fakeLocalAppData,
        USERPROFILE: fakeHome,
      }
    : { HOME: fakeHome }),
};

const report = { platform: process.platform, arch: process.arch, bundleBytes: (await stat(bundle)).size };
let start = performance.now();
assert(await unpackExtension({ mcpbPath: bundle, outputDir: installed, silent: true }), 'the bundle did not unpack');
report.unpackMs = elapsed(start);
report.unpackedBytes = await treeBytes(installed);
assert(validateManifest(join(installed, 'manifest.json')), 'the manifest is not valid');
const manifest = JSON.parse(await readFile(join(installed, 'manifest.json'), 'utf8'));

async function session(source, ask, extraEnv = {}) {
  const { command, args } = await getMcpConfigForManifest({
    manifest, extensionPath: installed, systemDirs: {}, userConfig: { acervo: source, estados: 'SE' }, pathSeparator: windows ? '\\' : '/',
  });
  const client = new Client({ name: 'mcpb-uv-proof', version: '1' });
  const transport = new StdioClientTransport({ command, args, env: { ...baseEnv, ...extraEnv } });
  const begin = performance.now();
  await client.connect(transport, { timeout: 120_000 });
  try {
    const connectMs = elapsed(begin);
    return { connectMs, ...await ask(client, begin), memoryBytes: memory(transport.pid) };
  } finally {
    await client.close();
  }
}

async function tender(client, begin) {
  const { isError, content, structuredContent } = await client.callTool(
    { name: 'get_tender', arguments: { control } }, undefined, { timeout: 120_000 },
  );
  assert(!isError, content[0].text);
  assert.equal(structuredContent.enderecoPNCP, 'https://pncp.gov.br/app/editais/11270608000152/2026/7');
  assert.match(structuredContent.objetoCompra, /fornecimento de medicamentos/);
  return { firstAnswerMs: elapsed(begin) };
}

// No page folder is set, so the pages are the ones beside the index, for a folder and for an address.
async function passage(client) {
  // Named, because the captured tender no longer takes proposals.
  const found = await client.callTool({ name: 'search', arguments: { words: 'medicamentos', controles: [control] } });
  assert(!found.isError, found.content[0].text);
  const [{ documento }] = found.structuredContent.trechos;
  const page = await client.callTool({ name: 'fetch', arguments: { control, url: documento, pagina: 1 } });
  assert(!page.isError, page.content[0].text);
  assert.match(page.structuredContent.texto, /Fornecimento de medicamentos/);
}

try {
  report.coldFolder = await session(fixture, async (client, begin) => {
    const answered = await tender(client, begin);
    const { tools } = await client.listTools();
    assert.deepEqual(tools.map(({ name }) => name), ['search', 'fetch', 'get_tender', 'list_changes', 'query']);
    const { first_day: since } = JSON.parse(await readFile(join(fixture, 'catalog.json'), 'utf8'));
    await passage(client);
    for (const [name, args] of [['list_changes', { since }],
      ['query', { sql: 'SELECT count(*) AS n FROM purchase' }]]) {
      const { isError, content } = await client.callTool({ name, arguments: args });
      assert(!isError, `${name}: ${content[0].text}`);
    }
    return { ...answered, tools: tools.length };
  });

  report.diskAfterInstall = {
    uvPythonBytes: await treeBytes(uvPython),
    uvCacheBytes: await treeBytes(uvCache),
    venvBytes: await treeBytes(join(installed, '.venv')),
  };

  report.warmFolder = await session(fixture, tender);

  // Public HTTPS check: uses the system's own root certificates to confirm no catalog exists there.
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
    requested = [];
    await session(`https://localhost:${host.address().port}`, async (client) => ({ said: await passage(client) }),
      { SSL_CERT_FILE: cert });
    assert(requested.includes('/pages/edital.jsonl'), requested.join(' '));
  } finally {
    host.close();
  }
} finally {
  await rm(kept, { recursive: true, force: true });
  await rm(root, { recursive: true, force: true });
}
console.log(JSON.stringify(report, null, 2));

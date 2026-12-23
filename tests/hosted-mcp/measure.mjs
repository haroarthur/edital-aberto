import { execFileSync, spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdir, mkdtemp, readdir, rm, lstat, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { performance } from 'node:perf_hooks';

async function fileBytes(dir) {
  let bytes = 0;
  for (const item of await readdir(dir, { withFileTypes: true })) {
    const path = join(dir, item.name);
    if (item.isDirectory()) bytes += await fileBytes(path);
    else if (item.isFile()) bytes += (await lstat(path)).size;
  }
  return bytes;
}

function sampleRss(pid) {
  if (process.platform === 'win32') {
    return Number(execFileSync('powershell.exe', ['-NoProfile', '-Command',
      `(Get-Process -Id ${pid} -ErrorAction Stop).WorkingSet64`], { encoding: 'utf8' }));
  }
  return 1024 * Number(execFileSync('ps', ['-o', 'rss=', '-p', String(pid)], { encoding: 'utf8' }));
}

export async function measure(url, entry, method, params, check) {
  const root = await mkdtemp(join(tmpdir(), 'mcp-proof-'));
  let server;
  try {
    const archive = join(root, 'bundle.zip');
    const install = join(root, 'bundle');
    const emptyPath = join(root, 'empty-path');
    await Promise.all([mkdir(install), mkdir(emptyPath)]);
    let start = performance.now();
    const response = await fetch(url, { signal: AbortSignal.timeout(120_000) });
    if (!response.ok) throw Error(`Bundle download: HTTP ${response.status}`);
    const bytes = Buffer.from(await response.arrayBuffer());
    await writeFile(archive, bytes);
    const downloadMs = performance.now() - start;
    start = performance.now();
    execFileSync('tar', ['-xf', archive, '-C', install]);
    const extractMs = performance.now() - start;
    const installedFileBytes = await fileBytes(install);

    const env = Object.fromEntries(Object.entries(process.env)
      .filter(([key]) => !['path', 'node_options', 'pythonpath', 'pythonhome'].includes(key.toLowerCase())));
    env.PATH = emptyPath;
    start = performance.now();
    server = spawn(process.execPath, ['--permission', '--allow-fs-read=*', '--allow-fs-write=*',
      resolve(install, entry)], { cwd: install, env, stdio: ['pipe', 'pipe', 'inherit'] });
    const lines = createInterface({ input: server.stdout });
    const result = new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(Error('Timed out waiting for the stdio response')), 30_000);
      const fail = (error) => { clearTimeout(timer); reject(error); };
      server.once('error', fail);
      server.once('exit', (code) => fail(Error(`Server exited before replying (${code})`)));
      server.stdin.on('error', fail);
      lines.on('line', (line) => {
        try {
          const reply = JSON.parse(line);
          if (reply.id !== 1) return;
          if (reply.error || !check(reply.result)) throw Error(`Unexpected response: ${line}`);
          clearTimeout(timer);
          resolve(reply.result);
        } catch (error) { fail(error); }
      });
    });
    server.stdin.write(`${JSON.stringify({ jsonrpc: '2.0', id: 1, method, params })}\n`);
    await result;
    const firstResponseMs = performance.now() - start;
    const serverRssBytes = sampleRss(server.pid);
    if (!(serverRssBytes > 0)) throw Error('No process RSS sample');
    const report = {
      platform: process.platform, arch: process.arch, node: process.version,
      downloadBytes: bytes.length, downloadMs: Math.round(downloadMs), extractMs: Math.round(extractMs),
      installedFileBytes, firstResponseMs: Math.round(firstResponseMs), serverRssBytes,
      pythonIsolation: 'empty PATH and Node child-process permission denied',
    };
    console.log(JSON.stringify(report, null, 2));
  } finally {
    if (server?.pid && server.exitCode === null && server.signalCode === null) {
      const exit = once(server, 'exit');
      server.kill();
      await exit;
    }
    await rm(root, { force: true, recursive: true });
  }
}

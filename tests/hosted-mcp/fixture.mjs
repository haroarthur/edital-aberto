import { spawnSync } from 'node:child_process';
import { createInterface } from 'node:readline';

for await (const line of createInterface({ input: process.stdin })) {
  const { id, method } = JSON.parse(line);
  let childProcessDenied = false;
  try {
    spawnSync(process.execPath, ['--version']);
  } catch (error) {
    childProcessDenied = error.code === 'ERR_ACCESS_DENIED';
  }
  console.log(JSON.stringify({ jsonrpc: '2.0', id, result: { pong: method === 'ping', childProcessDenied } }));
}

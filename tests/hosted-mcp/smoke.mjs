import { once } from 'node:events';
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { measure } from './measure.mjs';

const zip = await readFile(process.argv[2]);
const host = createServer((_, reply) => reply.end(zip));
host.listen(0, '127.0.0.1');
await once(host, 'listening');
try {
  await measure(`http://127.0.0.1:${host.address().port}/fixture.zip`, 'fixture.mjs',
    'ping', {}, (result) => result?.pong === true && result.childProcessDenied === true);
} finally {
  host.close();
}

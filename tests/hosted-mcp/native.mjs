import { once } from 'node:events';
import { createServer } from 'node:http';
import { createReadStream } from 'node:fs';
import { dirname, relative, resolve } from 'node:path';
import { measure } from './measure.mjs';

const [archive, fixture] = process.argv.slice(2, 4).map((path) => resolve(path));
const cwd = dirname(archive);
const host = createServer((_, reply) => createReadStream(archive)
  .on('error', (error) => reply.destroy(error)).pipe(reply));
host.listen(0, '127.0.0.1');
await once(host, 'listening');
const control = '11270608000152-1-000007/2026';
const link = 'https://pncp.gov.br/app/editais/11270608000152/2026/7';
const binary = process.platform === 'win32' ? 'edital-aberto.exe' : 'edital-aberto';
try {
  await measure(`http://127.0.0.1:${host.address().port}/edital-aberto.mcpb`, `server/${binary}`, 'tools/call',
    { name: 'get_tender', arguments: { control } }, ({ isError, structuredContent: data } = {}) =>
      !isError && data?.numeroControlePNCP === control && data.enderecoPNCP === link &&
      data.dados?.some(({ tabela, campo }) => tabela === 'purchase' &&
        campo?.objetoCompra?.toLowerCase().includes('fornecimento de medicamentos')),
    { cwd, args: ['--data', process.argv[4] === '--absolute' ? fixture : relative(cwd, fixture), '--states', 'SE'] });
} finally {
  host.close();
}

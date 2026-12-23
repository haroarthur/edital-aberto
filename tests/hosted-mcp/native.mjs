import { once } from 'node:events';
import { createServer } from 'node:http';
import { createReadStream } from 'node:fs';
import { dirname, relative, resolve } from 'node:path';
import { measure } from './measure.mjs';

const [archive, fixture] = process.argv.slice(2, 4).map((path) => resolve(path));
const cwd = dirname(archive);
const mode = process.argv[4];
const https = mode === '--https';
const source = https ? 'https://raw.githubusercontent.com/python/cpython/main'
  : mode === '--absolute' ? fixture : relative(cwd, fixture);
const host = createServer((_, reply) => createReadStream(archive)
  .on('error', (error) => reply.destroy(error)).pipe(reply));
host.listen(0, '127.0.0.1');
await once(host, 'listening');
const control = '11270608000152-1-000007/2026';
const link = 'https://pncp.gov.br/app/editais/11270608000152/2026/7';
const binary = process.platform === 'win32' ? 'edital-aberto.exe' : 'edital-aberto';
try {
  await measure(`http://127.0.0.1:${host.address().port}/edital-aberto.mcpb`, `server/${binary}`, 'tools/call',
    https ? { name: 'search', arguments: { words: 'medicamentos' } } : { name: 'get_tender', arguments: { control } },
    ({ isError, content, structuredContent: data } = {}) => https
      ? isError === true && content?.some(({ text }) => text === 'falta no acervo publicado o arquivo catalog.json')
      : !isError && data?.numeroControlePNCP === control && data.enderecoPNCP === link &&
        data.objetoCompra?.includes('fornecimento de medicamentos'),
    { cwd, args: ['--data', source, '--states', 'SE'] });
} finally {
  host.close();
}

SELECT itens, resultados, soma_disponivel, publicado, sem_resultado, atas, contratos
FROM homologacao WHERE aviso='11270608000152-1-000007/2026';

SELECT controle, detalhe, publicado, inicial, termos, variacao, calculado
FROM aditivos WHERE aviso='13098736000196-1-000136/2025';

SELECT categoria, eventos FROM retificacao
WHERE aviso='13112289000182-1-000010/2026' ORDER BY categoria;

SELECT numero, localizador, texto, url, sha256 FROM trecho
WHERE aviso='13118245000160-1-000029/2026';

SELECT documento, origem, detectado, bytes, sha256 FROM anexo
WHERE aviso='13128814000158-1-000144/2026' AND detectado='xlsm' ORDER BY origem;

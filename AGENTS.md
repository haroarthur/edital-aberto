# Edital Aberto

## Antes de cada envio

Antes de cada `git push`, instale o extra de teste e rode o `pytest` como mostra a seção [Contribuir do README](README.md#contribuir).

Os testes de OCR precisam dos dados de português do Tesseract: `tesseract --list-langs` precisa listar `por`. Sem eles, 3 testes falham no macOS.

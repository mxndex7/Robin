# Bibliotecas locais

Baixadas uma vez do registro npm (`npm pack`) e copiadas sem alteração. Nada é carregado de CDN.

| Pacote | Versão | Arquivos | Licença |
|---|---|---|---|
| marked | 18.1.1 | `marked/marked.esm.js` | MIT (`marked/LICENSE`) |
| dompurify | 3.4.17 | `dompurify/purify.es.js` (de `dist/purify.es.mjs`) | Apache-2.0 ou MPL-2.0 (`dompurify/LICENSE*`) |
| @highlightjs/cdn-assets | 11.12.0 | `highlight/core.min.js`, `highlight/languages/*.min.js` | BSD-3-Clause (`highlight/LICENSE`) |
| @fontsource-variable/atkinson-hyperlegible-next | 5.3.0 | `../assets/fonts/AtkinsonHyperlegibleNext-Variable.woff2` e `AtkinsonHyperlegibleNext-Italic-Variable.woff2` (subconjunto latino) | SIL OFL 1.1 (`../assets/fonts/LICENSE-AtkinsonHyperlegibleNext-OFL.txt`) |
| @fontsource-variable/newsreader | 5.3.0 | `../assets/fonts/Newsreader-Variable.woff2` (peso e tamanho óptico, subconjunto latino) | SIL OFL 1.1 (`../assets/fonts/LICENSE-Newsreader-OFL.txt`) |
| @fontsource/ibm-plex-mono | 5.3.0 | `../assets/fonts/IBMPlexMono-*.woff2` (normal 400 e 600, itálico 400, subconjunto latino) | SIL OFL 1.1 (`../assets/fonts/LICENSE-IBMPlexMono-OFL.txt`) |
| geist | 1.8.2 | `../assets/fonts/GeistMono-Variable.woff2` (reserva de símbolos no código e no editor) | SIL OFL 1.1 (`../assets/fonts/LICENSE-Geist-OFL.txt`) |

O `purify.es.mjs` foi renomeado para `.js` porque o servidor local do pywebview decide o MIME pela extensão.
O subconjunto latino cobre o português. As reservas incluem Segoe UI na interface, Georgia na saudação e Geist Mono no código.

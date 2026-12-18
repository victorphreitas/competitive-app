# Scraper — Planos Vivo Controle (27 capitais)

Extrai **todos os dados dos cards** dentro do container
`div.container.glider-container` (componente `unique-card-container-component`)
da página de Planos Vivo Controle, para as **27 capitais** do Brasil.

## Arquivos
| Arquivo | Função |
|---|---|
| `vivo_parser.py` | Parser puro: recebe HTML → devolve `list[dict]` dos cards. |
| `vivo_scraper.py` | Baixa a página regionalizada por capital e exporta JSON + CSV. |
| `planos_controle.json` / `.csv` | Saídas geradas ao rodar o scraper. |

## Estratégia (por que é simples)

1. **A página é renderizada no servidor (SSR).** Os cards já vêm prontos no
   HTML — não precisa de Selenium/Playwright nem de executar o JavaScript da
   Vivo. Um simples `GET` com `requests` resolve. (O `data-controller="card-unico"`
   é só o glider/carrossel visual; os dados já estão no DOM inicial.)

2. **A regionalização é 100% por cookie.** O que muda a oferta por cidade são
   4 cookies. Basta trocá-los a cada requisição:
   ```
   vivo_reg_city   = brasilia        # slug da cidade (minúsculo, sem acento)
   vivo_reg_state  = DF
   regional        = DF
   vivo_reg_ddd    = 61
   ```
   (`vivo_pretty_city` em base64 é cosmético; o scraper preenche por conveniência.)
   Você **não** precisa dos cookies de sessão/tracking (`_ga`, `_fbp`, `__cf_bm`,
   `mbox`, etc.) para pegar o conteúdo — eles são de analytics.

3. **Nº de cards varia por cidade.** O container tem "slots" (`card-unique-renderer`);
   alguns vêm **vazios**. Ex.: no HTML de Brasília há 9 slots, mas só **8 cards**
   preenchidos. O parser ignora slots sem `.unique-card__plan`, então cidades com
   mais/menos ofertas são tratadas automaticamente. O campo `qtd_cards` reporta
   quantos vieram.

4. **`card-exclusive-offer`.** Essa classe extra que você citou não aparece nesta
   versão da página (aqui é só `container glider-container`). O seletor do parser
   casa pela classe-base, então funciona com ou sem `card-exclusive-offer`.

## Campos extraídos por card
- `plano`, `internet_destaque` (ex.: "51 GB"), `etiqueta` (ex.: "Melhor oferta")
- `preco` (de `data-original-price`) e `oferta_principal` (código `offer=` do CTA)
- `codigo_oferta_rgc` (ex.: `VIV202600030945` — condições da oferta)
- `composicao_internet` (franquia + bônus), `destaques_cobranded` (Netflix, Gemini…)
- `bonus_opcional` (switch "+10 GB por R$5": preço, GB e a `offer` alternativa)
- `detalhes[]` (todos os itens do "Mais detalhes": título, descrição e apps)
- `cta_url`, `card_id`, `exclusive_offer`

## Como rodar
```bash
pip install requests beautifulsoup4 lxml

python vivo_scraper.py                 # 27 capitais -> planos_controle.json/.csv
python vivo_scraper.py --capital SP    # só São Paulo
python vivo_scraper.py --delay 3       # 3s entre requisições (mais educado)

# testar só o parser em um HTML salvo:
python vivo_parser.py response.html
```

## Observações de produção
- **Cloudflare (`__cf_bm`)**: o domínio usa proteção anti-bot. Em volume/velocidade
  alta pode vir 403/429. Boas práticas: `--delay` ≥ 2s, User-Agent realista (já
  incluso), reaproveitar a `Session`. Se aparecer bloqueio persistente, uma opção
  é rodar via `curl_cffi`/`cloudscraper` ou um browser headless **só** para obter
  os cookies e então seguir com `requests`.
- **Robustez**: falha em uma capital não derruba as demais (registra `erro` no JSON).
- **Encoding**: forçado UTF-8; CSV sai como `utf-8-sig` (abre certo no Excel).

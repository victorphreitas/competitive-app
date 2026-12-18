# Arquitetura do competitive-app

## Visao geral

- `run_scrapers.py`: executa sequencialmente os scrapers de Claro, TIM e Vivo.
- `scrapers/operadoras/`: coletores, parsers, dados de entrada e fixtures por operadora.
- `exportar_ofertas.py`: audita outputs e, quando solicitado, cria CSV/JSON consolidados na raiz.
- `dashboard/`: HTML vigente, auditoria do dashboard e skill de atualizacao.
- `requirements.txt`: dependencias Python do projeto.
- `docs/`: fluxo operacional e documentacao.

BTL fica fora deste repositorio por enquanto.

## Arvore relevante

```text
competitive-app/
|-- dashboard/
|   |-- dashboard-competitive-br-v43-1412.html
|   |-- audit/
|   |   `-- audit_radar.py
|   `-- skill/
|       `-- Skill-atualizar-dash-v19.md
|-- docs/
|   |-- ARQUITETURA.md
|   `-- FLUXO.md
|-- requirements.txt
|-- run_scrapers.py
|-- exportar_ofertas.py
`-- scrapers/
    `-- operadoras/
        |-- claro/
        |-- tim/
        `-- vivo/
```

## Scrapers

O orquestrador declara 12 jobs em `scraper_jobs()`. Os arquivos sao executados
no diretorio de cada operadora para preservar caminhos relativos e convencoes
de output.

| Operadora | Job | Arquivo(s) | Saida observada pelo orquestrador |
|---|---|---|---|
| Claro | Controle | `claro_controle_scrapper.py` | `output/claro_controle_*.json/csv` |
| Claro | Controle Flex | `claro_flex_scraper.py` | `output/claro_controle_flex_*.json/csv` |
| Claro | Pos-pago | `baixar_html_claro_pos.py` + `claro_pospago_scraper.py` | atualiza `pos.html`; depois `output/claro_pos_ofertas_*.json/csv` |
| Claro | Pre-pago | `claro_pre_scraper.py` | `output/claro_pre_*.json/csv` |
| TIM | Controle | `tim_controle_scraper.py` | `output/tim_controle_*.json/csv` |
| TIM | Controle Fit | `tim_fit_scraper.py` | `output/tim_controle_fit_*.json/csv` |
| TIM | Pos-pago | `tim_pos_pago_scrapper.py` | `output/tim_pos_pago_*.json/csv` |
| TIM | Pre-pago | `tim_pre_scraper.py` | `output/tim_pre_*.json/csv` |
| Vivo | Controle | `vivo_controle_scrapper.py` | `output/vivo_controle_*.json/csv` |
| Vivo | Controle Lite | `vivo_lite_scraper.py` | `output/vivo_controle_lite_*.json/csv` |
| Vivo | Pos-pago | `vivo_pospago_scraper.py` | `output/vivo_pospago_*.json/csv` |
| Vivo | Pre-pago | `vivo_pre_scraper.py` | `output/vivo_pre_*.json` |

`vivo_parser.py` e um parser usado pelo Vivo Controle, nao um job independente.

## Orquestrador

Os jobs rodam em sequencia. O Claro Pos-pago tem duas etapas: o downloader
atualiza e valida `pos.html`; somente se ele foi criado, nao esta vazio e foi
atualizado nessa execucao, o parser e iniciado. Falhas sao registradas e nao
impedem os demais jobs de rodar.

Os logs centrais ficam em `logs/run_scrapers_<timestamp>.log`. O sumario final
mostra status, duracao, contagem aproximada de registros nos JSON novos e
caminhos de output.

Filtros aceitos:

```powershell
python run_scrapers.py
python run_scrapers.py --operadora vivo
python run_scrapers.py --segmento pospago
python run_scrapers.py --operadora vivo --segmento pos-pago
```

Operadoras: `claro`, `tim`, `vivo`. Segmentos: `controle`, `pospago`,
`pos-pago`, `prepago`, `pre-pago`.

## Exportacao e dashboard

`exportar_ofertas.py --dry-run` inspeciona os dados sem exportar. A execucao
normal cria CSV/JSON consolidados na raiz, em `CSV/` e `JSON/`.

A atualizacao do dashboard e faseada por operadora (Claro, Vivo, TIM), seguida
da auditoria em `dashboard/audit/audit_radar.py` e da entrega do novo HTML e do
relatorio. O procedimento detalhado e mantido na
[skill de atualizacao](../dashboard/skill/Skill-atualizar-dash-v19.md); o
[fluxo](FLUXO.md) resume as etapas.

## Ambiente Python

Instale as dependencias fixadas no manifesto raiz:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Os scrapers dependem de rede e da disponibilidade dos sites, alem de limites
de requisicao e eventuais mecanismos anti-automacao.

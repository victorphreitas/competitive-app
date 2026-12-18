# Arquitetura do competitive-app

## Visao geral

- `backend/`: API e servicos de backend.
- `frontend/`: aplicacao de apresentacao.
- `scrapers/operadoras/`: coletores por operadora e segmento.
- `scrapers/core/`: reservado para componentes compartilhados; atualmente vazio.
- `run_scrapers.py`: orquestrador na raiz.

## Arvore relevante

```text
competitive-app/
|-- backend/
|-- frontend/
|-- scrapers/
|   |-- requirements.txt
|   |-- operadoras/
|       |-- claro/
|       |-- tim/
|       `-- vivo/
|-- docs/ARQUITETURA.md
|-- logs/                         # criado pelo orquestrador
`-- run_scrapers.py
```

## Scrapers

| Operadora | Segmento | Arquivo | Execucao | Output |
|---|---|---|---|---|
| Claro | Controle | `claro_controle_scrapper.py` | `--input capitais_claro_brasil.json --output-dir output` | `output/claro_controle_frontend_<DATA>.json/csv`, erros e resumo |
| Claro | Pos-pago | `baixar_html_claro_pos.py` + `claro_pospago_scraper.py` | baixa `pos.html` e executa `--input pos.html` | `output/claro_pos_ofertas_<DATA>.json/csv` |
| TIM | Controle | `tim_controle_scraper.py` | `--output-dir output` | `output/tim_controle_<DATA>.json/csv` |
| TIM | Pos-pago | `tim_pos_pago_scrapper.py` | `--output-dir output` | `output/tim_pos_pago_<DATA>.json/csv` |
| Vivo | Controle | `vivo_controle_scrapper.py` | sem argumentos | `output/vivo_controle_<DATA>.json/csv` |
| Vivo | Pos-pago | `vivo_pospago_scraper.py` | sem argumentos | `output/vivo_pospago_<DATA>.json/csv` |

`vivo_parser.py` nao e um scraper independente: e um parser usado pelo Vivo Controle.

## Orquestrador

`run_scrapers.py` possui uma configuracao declarativa em `scraper_jobs()`. Cada entrada informa operadora, segmento, script, `cwd` e argumentos. O processo e sequencial, preservando um ponto simples para futura paralelizacao. Atualmente sao seis jobs ativos; o scraper Vivo Pos-pago via API foi descontinuado.

Cada scraper e executado com `subprocess` e com o `cwd` original. Assim, os scripts continuam usando seus arquivos relativos, checkpoints e convencoes de output sem alteracao. O Claro Pos-pago possui duas etapas sequenciais: `baixar_html_claro_pos.py` atualiza e valida `pos.html`; somente depois o orquestrador executa `claro_pospago_scraper.py --input pos.html`. Se o download falhar, se `pos.html` nao for criado, estiver vazio ou nao tiver sido atualizado na execucao, a segunda etapa e bloqueada e o motivo fica registrado no log central. Uma falha nao interrompe os demais; ao fim, o orquestrador retorna `0` se todos terminarem com sucesso e `1` se algum falhar. Retorna `2` para filtro sem correspondencia.

O log central fica em `logs/run_scrapers_<timestamp>.log`. O sumario informa status, duracao, contagem aproximada de registros nos JSON novos e caminhos produzidos.

Filtros:

```powershell
python run_scrapers.py
python run_scrapers.py --operadora vivo
python run_scrapers.py --segmento pospago
python run_scrapers.py --operadora vivo --segmento pospago
```

Os valores aceitos para operadora sao `claro`, `tim` e `vivo`; para segmento, `controle`, `pospago` e `pos-pago`.

## Setup local

O arquivo de dependencias existente e `scrapers/requirements.txt`:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r scrapers\requirements.txt
python run_scrapers.py --operadora tim --segmento controle
```

O diretorio correto para executar diretamente um scraper continua sendo o seu proprio diretorio. Os READMEs de TIM e Vivo documentam testes com HTML local e filtros especificos.

## Dependencias e operacao

As dependencias consolidadas sao `requests`, `curl_cffi`, `beautifulsoup4`, `lxml` e `urllib3`. A coleta depende de rede, disponibilidade dos sites, rate limit e eventuais WAF/CAPTCHA.

Os scrapers TIM aceitam `--input-html`/`--input-regular`/`--input-familia` para testes locais. Claro Controle aceita `--limit`, `--delay`, `--jitter`, `--timeout` e `--uuids`; seus UUIDs default permanecem no proprio scraper. O orquestrador usa os defaults de producao.

Claro Pos-pago e Vivo Pos-pago HTML nao expoem CLI: seus argumentos, headers, cookies, delays e arquivos de saida continuam definidos no codigo. Para Claro Pos-pago, o downloader continua responsavel pela requisicao e validacao do HTML, enquanto o scraper continua responsavel pelo parsing e pela gravacao de `claro_pos_ofertas_<DATA>.json/csv`.

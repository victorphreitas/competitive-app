# competitive-app

Pipeline local de coleta de ofertas moveis de Claro, TIM e Vivo e manutencao do
Radar Competitivo em um HTML autocontido. O escopo BTL fica fora deste
repositorio por enquanto.

## Estrutura

- `scrapers/operadoras/`: scrapers, parsers e dados de entrada por operadora.
- `run_scrapers.py`: orquestrador sequencial das coletas.
- `exportar_ofertas.py`: auditoria e exportacao opcional dos outputs.
- `dashboard/`: HTML, auditoria e skill de atualizacao.
- `docs/`: [arquitetura](docs/ARQUITETURA.md) e [fluxo](docs/FLUXO.md).

## Dependencias

Use Python e instale as versoes fixadas no manifesto:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Coletas

O orquestrador executa os jobs em sequencia. Pode-se filtrar por operadora
e/ou segmento:

```powershell
python run_scrapers.py --operadora tim --segmento controle
```

Os scrapers consultam sites externos; a execucao depende de rede e da
disponibilidade dessas fontes. Outputs e logs sao locais e ignorados pelo Git.

Para inspecionar os outputs consolidados sem exportar, execute
`python exportar_ofertas.py --dry-run`.

## Atualizacao do dashboard

Consulte [COMO-ATUALIZAR-DASHBOARD.md](COMO-ATUALIZAR-DASHBOARD.md). A fonte
unica do procedimento e a
[skill](dashboard/skill/Skill-atualizar-dash-v19.md).

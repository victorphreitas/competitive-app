# Scraper TIM Controle por UF e DDD

## Estrategia

O scraper consulta as rotas regionais da pagina TIM Controle e extrai o objeto `drupalSettings.ofertas` presente no HTML. Esse objeto contem os dados completos das ofertas, incluindo SKU, preco, franquia, beneficios, regioes e DDDs publicados.

O CSV possui uma linha para cada combinacao `oferta x DDD`. O JSON preserva tanto os campos tratados quanto o objeto bruto de cada oferta, facilitando auditorias futuras.

## Instalacao

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

No Windows PowerShell, a ativacao e:

```powershell
.venv\Scripts\Activate.ps1
```

## Executar todas as UFs e DDDs

```bash
python tim_controle_scraper.py --output-dir output
```

O site separa `sp` e `sp-interior`, portanto sao 28 rotas comerciais para as 27 UFs.

## Executar rotas especificas

```bash
python tim_controle_scraper.py --routes ma rj sp sp-interior --output-dir output
```

## Testar com HTML salvo

```bash
python tim_controle_scraper.py \
  --input-html result.html \
  --output-dir output_teste
```

## Saidas

- `tim_controle_ofertas.json`: dados completos, metadados das paginas e objeto bruto das ofertas.
- `tim_controle_ofertas.csv`: dados tratados, separados por ponto e virgula e codificados em UTF-8 com BOM para abrir corretamente no Excel.

## Observacoes

- O script nao tenta contornar WAF, CAPTCHA ou controles de acesso.
- Se a requisicao direta retornar HTTP 403, salve o HTML pelo fluxo normal do navegador e valide o parser com `--input-html`.
- A primeira implementacao processa todos os DDDs publicados. A filtragem para os DDDs das 27 capitais pode ser adicionada em uma segunda etapa sem alterar o parser das ofertas.
- A chave de deduplicacao usa `nid + sku + ddd + preco`, preservando variacoes de preco da mesma oferta.

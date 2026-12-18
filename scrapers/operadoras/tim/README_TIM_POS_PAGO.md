# Scraper TIM Pos-Pago

Extrai TIM Black individual e TIM Black Familia no mesmo pipeline, mantendo `produto` e `subsegmento` separados. A fonte principal e `drupalSettings.ofertas`, e o CSV possui uma linha por `produto x oferta x DDD`.

## Instalar

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements_pos_pago.txt
```

## Rodar os dois produtos em todas as rotas

```powershell
python tim_pos_pago_scraper.py --output-dir output
```

## Rodar apenas um produto

```powershell
python tim_pos_pago_scraper.py --products regular --output-dir output_regular
python tim_pos_pago_scraper.py --products familia --output-dir output_familia
```

## Testar com os HTMLs fornecidos

```powershell
python tim_pos_pago_scraper.py `
  --input-regular pos-pago_regular.html `
  --input-familia pos-pago_familia.html `
  --output-dir output_teste
```

## Saidas

- `tim_pos_pago_ofertas.json`: dados tratados, metadados e objeto bruto de cada oferta.
- `tim_pos_pago_ofertas.csv`: uma linha por produto, oferta e DDD, separado por `;`, UTF-8 com BOM.

O script nao utiliza os cookies temporarios copiados do navegador e nao tenta contornar WAF ou CAPTCHA.

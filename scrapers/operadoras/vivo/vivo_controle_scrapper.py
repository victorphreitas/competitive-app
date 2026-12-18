"""
vivo_scraper.py
---------------
Scraper dos planos Vivo Controle para as 27 capitais do Brasil.

Estratégia (ver README):
  1. A página é renderizada no servidor (SSR) — os cards já vêm no HTML.
     Logo, NÃO precisamos de browser headless: basta um GET com os cookies
     de regionalização corretos.
  2. A regionalização é controlada por 4 cookies:
        vivo_reg_city, vivo_reg_state, regional, vivo_reg_ddd
     (+ vivo_pretty_city em base64, opcional/cosmético).
  3. Para cada capital, trocamos esses cookies, baixamos o HTML e passamos
     para o parser (vivo_parser.parse_cards), que devolve a lista de cards.
  4. Cada card tem o toggle "+10 GB por R$5": o parser já entrega os dois
     estados (off/on) em `variacoes_toggle`, com GB/preço/offer de cada um.

SAÍDAS: vivo_controle_<DATA>.json  e  vivo_controle_<DATA>.csv
        <DATA> = data de extração (dia da execução) no formato AAAA-MM-DD.
        Pode ser sobrescrito com --out (nesse caso o prefixo informado é usado).

Uso:
    python vivo_scraper.py                 # roda as 27 capitais
    python vivo_scraper.py --capital SP    # roda só uma
    python vivo_scraper.py --delay 3       # pausa entre requisições
"""

import argparse
import base64
import json
from pathlib import Path
import time
import csv
from datetime import datetime

import requests

from vivo_parser import parse_cards

URL = "https://www.vivo.com.br/para-voce/produtos-e-servicos/para-o-celular/planos-controle"

# Data de extração (capturada uma vez no início da execução).
# Usada no NOME dos arquivos de saída (default do --out).
DATA_EXTRACAO = datetime.now().strftime("%Y-%m-%d")

# 27 capitais: (UF, nome, slug_cidade, ddd)
CAPITAIS = [
    ("AC", "Rio Branco",     "rio branco",     "68"),
    ("AL", "Maceió",         "maceio",         "82"),
    ("AP", "Macapá",         "macapa",         "96"),
    ("AM", "Manaus",         "manaus",         "92"),
    ("BA", "Salvador",       "salvador",       "71"),
    ("CE", "Fortaleza",      "fortaleza",      "85"),
    ("DF", "Brasília",       "brasilia",       "61"),
    ("ES", "Vitória",        "vitoria",        "27"),
    ("GO", "Goiânia",        "goiania",        "62"),
    ("MA", "São Luís",       "sao luis",       "98"),
    ("MT", "Cuiabá",         "cuiaba",         "65"),
    ("MS", "Campo Grande",   "campo grande",   "67"),
    ("MG", "Belo Horizonte", "belo horizonte", "31"),
    ("PA", "Belém",          "belem",          "91"),
    ("PB", "João Pessoa",    "joao pessoa",    "83"),
    ("PR", "Curitiba",       "curitiba",       "41"),
    ("PE", "Recife",         "recife",         "81"),
    ("PI", "Teresina",       "teresina",       "86"),
    ("RJ", "Rio de Janeiro", "rio de janeiro", "21"),
    ("RN", "Natal",          "natal",          "84"),
    ("RS", "Porto Alegre",   "porto alegre",   "51"),
    ("RO", "Porto Velho",    "porto velho",    "69"),
    ("RR", "Boa Vista",      "boa vista",      "95"),
    ("SC", "Florianópolis",  "florianopolis",  "48"),
    ("SP", "São Paulo",      "sao paulo",      "11"),
    ("SE", "Aracaju",        "aracaju",        "79"),
    ("TO", "Palmas",         "palmas",         "63"),
]

HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,"
              "image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "max-age=0",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
    "sec-ch-ua": '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Referer": URL,
}


def build_cookies(slug_cidade, uf, ddd):
    """Monta os cookies de regionalização para uma capital."""
    pretty = base64.b64encode(slug_cidade.title().encode("utf-8")).decode("utf-8")
    return {
        "vivo_reg_city": slug_cidade,
        "vivo_reg_state": uf,
        "regional": uf,
        "vivo_reg_ddd": ddd,
        "vivo_pretty_city": pretty,
    }


def fetch_html(session, slug_cidade, uf, ddd, timeout=30):
    """Faz o GET regionalizado e devolve o HTML."""
    cookies = build_cookies(slug_cidade, uf, ddd)
    resp = session.get(URL, headers=HEADERS, cookies=cookies, timeout=timeout)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    return resp.text


def scrape_capital(session, uf, nome, slug, ddd):
    """Baixa e faz o parse dos cards de uma capital."""
    html = fetch_html(session, slug, uf, ddd)
    cards = parse_cards(html)
    return {
        "uf": uf,
        "cidade": nome,
        "ddd": ddd,
        "qtd_cards": len(cards),
        "coletado_em": datetime.now().isoformat(timespec="seconds"),
        "cards": cards,
    }


def flatten_for_csv(resultados):
    """
    Achata (uf, cidade, card, estado_toggle) em linhas para CSV.
    Cada card gera 2 linhas: toggle OFF e toggle ON.
    """
    linhas = []
    for r in resultados:
        for c in r["cards"]:
            var = c.get("variacoes_toggle") or {}
            estados = []
            if var:
                estados = [("OFF", var["off"]), ("ON", var["on"])]
            else:
                # card sem toggle -> uma linha só (base)
                estados = [("OFF", {
                    "gb": None, "preco": c.get("preco"),
                    "offer": c.get("oferta_principal"), "checkout_url": c.get("cta_url"),
                })]
            for nome_estado, est in estados:
                linhas.append({
                    "uf": r["uf"],
                    "cidade": r["cidade"],
                    "ddd": r["ddd"],
                    "plano": c.get("plano"),
                    "toggle": nome_estado,
                    "gb": est.get("gb"),
                    "preco": est.get("preco"),
                    "offer": est.get("offer"),
                    "internet_destaque": c.get("internet_destaque"),
                    "etiqueta": c.get("etiqueta"),
                    "codigo_oferta_rgc": c.get("codigo_oferta_rgc"),
                    "composicao_internet": " | ".join(c.get("composicao_internet") or []),
                    "destaques_cobranded": " | ".join(c.get("destaques_cobranded") or []),
                    "bonus_descricao": (c.get("bonus_opcional") or {}).get("descricao"),
                    "checkout_url": est.get("checkout_url"),
                })
    return linhas


def main():
    ap = argparse.ArgumentParser(description="Scraper de planos Vivo Controle por capital.")
    ap.add_argument("--capital", help="Rodar só uma UF (ex.: SP). Padrão: todas.")
    ap.add_argument("--delay", type=float, default=2.0, help="Pausa (s) entre requisições.")
    ap.add_argument("--out", default=f"output/vivo_controle_{DATA_EXTRACAO}",
                    help="Prefixo dos arquivos de saída. "
                        "Padrão: output/vivo_controle_<DATA> (data da execução).")
    args = ap.parse_args()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)

    alvos = CAPITAIS
    if args.capital:
        alvos = [c for c in CAPITAIS if c[0].upper() == args.capital.upper()]
        if not alvos:
            raise SystemExit(f"Capital '{args.capital}' não encontrada.")

    session = requests.Session()
    resultados = []

    for uf, nome, slug, ddd in alvos:
        try:
            r = scrape_capital(session, uf, nome, slug, ddd)
            print(f"[OK]   {uf} {nome:<16} -> {r['qtd_cards']} cards")
            resultados.append(r)
        except Exception as e:
            print(f"[ERRO] {uf} {nome:<16} -> {e}")
            resultados.append({
                "uf": uf, "cidade": nome, "ddd": ddd,
                "qtd_cards": 0, "erro": str(e), "cards": [],
                "coletado_em": datetime.now().isoformat(timespec="seconds"),
            })
        time.sleep(args.delay)

    # --- Exporta JSON ---
    json_path = f"{args.out}.json"
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(resultados, fh, ensure_ascii=False, indent=2)

    # --- Exporta CSV (2 linhas por card: OFF e ON) ---
    linhas = flatten_for_csv(resultados)
    csv_path = f"{args.out}.csv"
    if linhas:
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(linhas[0].keys()))
            w.writeheader()
            w.writerows(linhas)

    total = sum(r["qtd_cards"] for r in resultados)
    print(f"\nConcluído: {len(resultados)} capitais, {total} cards ({len(linhas)} linhas OFF+ON).")
    print(f"  JSON -> {json_path}")
    print(f"  CSV  -> {csv_path}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
claro_pre_scraper.py
Extrai as ofertas do Prezao (Claro Pre) a partir do __NEXT_DATA__ da pagina
https://www.claro.com.br/celular/planos-pre/prezao

MECANICA (validada no HTML de resposta):
  - A pagina e SSR por requisicao (gssp=true) e injeta pageProps.userCitySegment.
  - O DOM renderizado JA VEM FILTRADO pela cidade/DDD do visitante.
  - O __NEXT_DATA__ NAO vem filtrado: traz TODAS as abas/ofertas + as regras
    de segmentacao (ddds/ufs/cities) de cada uma.
  => Logo, 1 requisicao basta. A expansao por cidade e feita localmente
     aplicando as regras de segmentacao.

Saidas: output/claro_pre_AAAA-MM-DD.json / .csv  (grao: oferta x cidade)
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

URL = "https://www.claro.com.br/celular/planos-pre/prezao"

# Pasta padrao de saida (criada automaticamente se nao existir).
OUTPUT_DIR = "output"
# Prefixo dos arquivos gerados -> claro_pre_{DATA DE EXTRACAO}.json / .csv
FILE_PREFIX = "claro_pre"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}

# clr_hcms_prehome=false evita o interstitial de pre-home.
COOKIES = {"clr_hcms_prehome": "false"}

# 27 capitais -> DDD principal
CAPITAIS = [
    ("Rio Branco", "AC", "68"), ("Maceio", "AL", "82"), ("Macapa", "AP", "96"),
    ("Manaus", "AM", "92"), ("Salvador", "BA", "71"), ("Fortaleza", "CE", "85"),
    ("Brasilia", "DF", "61"), ("Vitoria", "ES", "27"), ("Goiania", "GO", "62"),
    ("Sao Luis", "MA", "98"), ("Cuiaba", "MT", "65"), ("Campo Grande", "MS", "67"),
    ("Belo Horizonte", "MG", "31"), ("Belem", "PA", "91"), ("Joao Pessoa", "PB", "83"),
    ("Curitiba", "PR", "41"), ("Recife", "PE", "81"), ("Teresina", "PI", "86"),
    ("Rio de Janeiro", "RJ", "21"), ("Natal", "RN", "84"), ("Porto Alegre", "RS", "51"),
    ("Porto Velho", "RO", "69"), ("Boa Vista", "RR", "95"), ("Florianopolis", "SC", "48"),
    ("Sao Paulo", "SP", "11"), ("Aracaju", "SE", "79"), ("Palmas", "TO", "63"),
]

NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', re.S
)


# ----------------------------------------------------------------------------- coleta
def carregar_next_data(origem: str | None) -> dict:
    """origem = None -> baixa da web; caso contrario, le arquivo .html local."""
    if origem:
        html = Path(origem).read_text(encoding="utf-8")
    else:
        r = requests.get(URL, headers=HEADERS, cookies=COOKIES, timeout=30)
        r.raise_for_status()
        html = r.text
    m = NEXT_DATA_RE.search(html)
    if not m:
        raise RuntimeError("__NEXT_DATA__ nao encontrado (layout mudou?).")
    return json.loads(m.group(1))


# ----------------------------------------------------------------------------- regras
def extrair_regras(segments_container) -> dict:
    """Le segments.data[] e devolve {'ddds': [...], 'ufs': [...], 'cidades': [...]}."""
    regras = {"ddds": [], "ufs": [], "cidades": []}
    if not isinstance(segments_container, dict):
        return regras
    for seg in segments_container.get("data") or []:
        if not isinstance(seg, dict):
            continue
        regras["ddds"] += [str(x) for x in (seg.get("ddds") or [])]
        regras["ufs"] += [str(x) for x in (seg.get("ufs") or [])]
        for c in seg.get("cities") or []:
            regras["cidades"].append(c if isinstance(c, str) else json.dumps(c, ensure_ascii=False))
    for k in regras:
        regras[k] = sorted(set(regras[k]))
    return regras


def aplica_regra(regras: dict, uf: str, ddd: str) -> bool:
    """Sem restricao => nacional. Com restricao => precisa casar DDD ou UF."""
    if not regras["ddds"] and not regras["ufs"]:
        return True
    if regras["ddds"] and ddd in regras["ddds"]:
        return True
    if regras["ufs"] and uf in regras["ufs"]:
        return True
    return False


# ----------------------------------------------------------------------------- parsing
def _txt(node, campo="children"):
    return (node or {}).get(campo) if isinstance(node, dict) else None


def parse_card(card: dict) -> dict:
    """Normaliza 1 card_360 em um dicionario de oferta."""
    precos, condicoes = [], []
    for a in card.get("actions") or []:
        p = (a.get("price") or {}).get("price")
        if p:
            precos.append(p)
        if a.get("condition"):
            condicoes.append(a["condition"])

    beneficios = []
    for det in card.get("detail") or []:
        lbl = det.get("label")
        val = ((det.get("group") or {}).get("value")) if isinstance(det.get("group"), dict) else None
        beneficios.append(f"{val} {lbl}".strip() if val else (lbl or ""))

    tags = [t.get("children") for t in (card.get("chips") or []) if t.get("children")]

    return {
        "contexto": _txt(card.get("context")),
        "titulo": _txt(card.get("heading")),
        "descricao": _txt(card.get("description")),
        "preco": precos[0] if precos else None,
        "precos_todos": " | ".join(precos) or None,
        "condicao": condicoes[0] if condicoes else None,
        "beneficios": " | ".join([b for b in beneficios if b]) or None,
        "tags": " | ".join(tags) or None,
    }


def coletar_ofertas(next_data: dict) -> list[dict]:
    """Percorre body[] procurando tab_select -> abas -> card_360."""
    pp = next_data["props"]["pageProps"]
    body = pp["dynamicComponents"]["body"]
    ofertas = []

    for comp in body:
        if comp.get("name") != "tab_select":
            continue
        for idx_aba, aba in enumerate(comp["data"]["data"]):
            regras = extrair_regras(aba.get("segments"))
            escopo = "nacional" if not (regras["ddds"] or regras["ufs"]) else "regional"
            for bloco in aba.get("content") or []:
                if bloco.get("component") != "card_360":
                    continue
                for card in bloco["data"]["data"]:
                    o = parse_card(card)
                    o.update({
                        "aba": aba.get("title"),
                        "aba_index": idx_aba,
                        "escopo": escopo,
                        "restricao_ddds": ",".join(regras["ddds"]) or None,
                        "restricao_ufs": ",".join(regras["ufs"]) or None,
                        "_regras": regras,
                    })
                    ofertas.append(o)
    return ofertas


def expandir_por_capital(ofertas: list[dict], capturado_em: str, cidade_origem: dict) -> list[dict]:
    linhas = []
    for cidade, uf, ddd in CAPITAIS:
        for o in ofertas:
            if not aplica_regra(o["_regras"], uf, ddd):
                continue
            linha = {k: v for k, v in o.items() if k != "_regras"}
            linha.update({
                "cidade": cidade, "uf": uf, "ddd": ddd,
                "operadora": "Claro", "segmento": "Pre",
                "capturado_em": capturado_em,
                "cidade_requisicao": cidade_origem.get("name"),
                "url": URL,
            })
            linhas.append(linha)
    return linhas


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Scraper de ofertas Claro Pre (Prezao).")
    ap.add_argument("--html", help="usa um HTML local em vez de baixar (modo offline/teste)")
    ap.add_argument("--out", default=OUTPUT_DIR,
                    help=f"pasta de saida dos arquivos (default: {OUTPUT_DIR})")
    args = ap.parse_args()

    nd = carregar_next_data(args.html)
    pp = nd["props"]["pageProps"]
    cidade_origem = pp.get("userCitySegment") or {}
    agora = datetime.now(timezone.utc).astimezone()
    capturado_em = agora.isoformat(timespec="seconds")

    ofertas = coletar_ofertas(nd)
    if not ofertas:
        print("[ERRO] nenhuma oferta encontrada - estrutura mudou.", file=sys.stderr)
        sys.exit(1)

    linhas = expandir_por_capital(ofertas, capturado_em, cidade_origem)

    # ---- destino: pasta output/ + nome com a data de extracao
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    data_extracao = agora.strftime("%Y-%m-%d")
    path_json = out_dir / f"{FILE_PREFIX}_{data_extracao}.json"
    path_csv = out_dir / f"{FILE_PREFIX}_{data_extracao}.csv"

    path_json.write_text(
        json.dumps(linhas, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    campos = [
        "operadora", "segmento", "cidade", "uf", "ddd", "aba", "escopo",
        "contexto", "titulo", "descricao", "preco", "precos_todos", "condicao",
        "beneficios", "tags", "restricao_ddds", "restricao_ufs",
        "capturado_em", "cidade_requisicao", "url", "aba_index",
    ]
    with open(path_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        w.writeheader()
        w.writerows(linhas)

    nac = sum(1 for o in ofertas if o["escopo"] == "nacional")
    reg = len(ofertas) - nac
    print(f"buildId............: {nd.get('buildId')}")
    print(f"cidade da requisicao: {cidade_origem.get('name')}/{cidade_origem.get('uf')} (DDD {cidade_origem.get('ddd')})")
    print(f"ofertas distintas..: {len(ofertas)}  ({nac} nacionais, {reg} regionais)")
    print(f"linhas geradas.....: {len(linhas)} (oferta x capital)")
    print(f"pasta de saida.....: {out_dir.resolve()}")
    print(f"arquivos...........: {path_json.name} / {path_csv.name}")
    for o in ofertas:
        if o["escopo"] == "regional":
            print(f"  [regional] {o['titulo']} -> DDDs {o['restricao_ddds']}")


if __name__ == "__main__":
    main()

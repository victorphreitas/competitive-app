#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tim_controle_fit_scraper.py
---------------------------
Scraper do TIM Controle Fit (anual e mensal) por UF.

Descobertas de engenharia reversa (ver CONTEXTO no README/relatório):
  1. A regionalizacao e' feita por PATH na URL: /{uf}/para-voce/planos/controle
     O <html> volta com atributos state="sp" ddd="11" -> sanity check.
  2. O HTML entregue contem TODAS as variantes regionais dos cards Fit.
     A selecao acontece no cliente pelo atributo regionalization-toggle="sp,sc,rn,ce".
     => Nao precisa de browser/Playwright. requests + BeautifulSoup basta.
  3. Preco/franquia canonicos ficam nos MODAIS (data-ic-franquia / data-ic-valor),
     nao no texto do card (o texto do card tem erros de copy da TIM).
  4. SKU sai do link de checkout: lojavirtualtim.com.br/PRM00XXXXX/flash-sales
  5. drupalSettings (script[data-drupal-selector=drupal-settings-json]) traz
     o mapa oficial regions{estado: {uf: [ddds]}} e o array "ofertas" (Controle regular).

Uso:
  python tim_controle_fit_scraper.py --ufs all
  python tim_controle_fit_scraper.py --ufs sp,rj,ce --out ./operadoras/tim/output
  python tim_controle_fit_scraper.py --from-file ./tim_fit.html --ufs sp,rj   # modo offline/teste
"""

import argparse
import csv
import json
import logging
import os
import random
import re
import sys
import time
from datetime import date, datetime

import requests
from bs4 import BeautifulSoup

# --------------------------------------------------------------------------
# Constantes
# --------------------------------------------------------------------------
BASE_URL = "https://www.tim.com.br/{uf}/para-voce/planos/controle"

UFS = [
    "ac", "al", "ap", "am", "ba", "ce", "df", "es", "go", "ma", "mt", "ms",
    "mg", "pr", "pb", "pa", "pe", "pi", "rj", "rn", "rs", "ro", "rr", "sc",
    "se", "sp", "sp-interior", "to",
]

HEADERS = {
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
               "image/avif,image/webp,image/apng,*/*;q=0.8"),
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24", "Google Chrome";v="131"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}

SKU_RE = re.compile(r"/(PRM\d+X)/", re.I)
GB_RE = re.compile(r"(\d+)\s*GB", re.I)
PRICE_RE = re.compile(r"R\$\s*([\d\.]+,\d{2}|\d+)", re.I)
PARCELA_RE = re.compile(r"(\d+)\s*x", re.I)

log = logging.getLogger("tim_fit")


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def build_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_uf(session: requests.Session, uf: str, retries: int = 3, timeout: int = 30) -> str:
    url = BASE_URL.format(uf=uf)
    for attempt in range(1, retries + 1):
        try:
            r = session.get(url, timeout=timeout,
                            headers={"Referer": "https://www.tim.com.br/para-voce/planos"})
            if r.status_code == 200 and "tim-carousel-article-content" in r.text:
                r.encoding = r.encoding or "utf-8"
                return r.text
            log.warning("[%s] status=%s len=%s (tentativa %s/%s)",
                        uf, r.status_code, len(r.text), attempt, retries)
        except requests.RequestException as exc:
            log.warning("[%s] erro de rede: %s (tentativa %s/%s)", uf, exc, attempt, retries)
        time.sleep(2 * attempt + random.random())
    raise RuntimeError(f"Falha ao baixar {url}")


# --------------------------------------------------------------------------
# Helpers de parsing
# --------------------------------------------------------------------------
def txt(node, default=""):
    return node.get_text(" ", strip=True) if node else default


def parse_drupal_settings(soup: BeautifulSoup) -> dict:
    tag = soup.find("script", attrs={"data-drupal-selector": "drupal-settings-json"})
    if not tag or not tag.string:
        return {}
    try:
        return json.loads(tag.string)
    except json.JSONDecodeError:
        log.warning("drupalSettings nao pode ser decodificado")
        return {}


def ddds_da_uf(settings: dict, uf: str):
    for _estado, mapa in (settings.get("regions") or {}).items():
        if uf in mapa:
            return mapa[uf]
    return []


def parse_modal(soup: BeautifulSoup, modal_id: str) -> dict:
    """Modal = fonte canonica de franquia, preco e beneficios."""
    modal = soup.find("div", id=modal_id)
    if not modal:
        return {}

    out = {
        "modal_id": modal_id,
        "franquia_modal": txt(modal.select_one("[data-ic-franquia]")) or None,
        "preco_modal": txt(modal.select_one("[data-ic-valor]")) or None,
        "cta_modal": None,
        "beneficios": {},
        "servicos_inclusos": [],
        "etiqueta_anatel": None,
        "etiqueta_pdf": None,
        "anexo_pdf": None,
    }

    cta = modal.select_one(".link-area a[href]")
    if cta and cta.get("href"):
        out["cta_modal"] = cta["href"]

    for item in modal.select(".card-item"):
        titulo = txt(item.select_one(".lista-item-nome .coh-wysiwyg"))
        desc_node = item.select_one(".lista-item-descricao .coh-wysiwyg")
        desc = txt(desc_node)
        if not titulo:
            continue
        out["beneficios"][titulo] = desc

        if titulo.lower().startswith("servi"):
            out["servicos_inclusos"] = [
                txt(sp) for sp in desc_node.select(".list-item span") if txt(sp)
            ]
        elif titulo.lower().startswith("etiqueta"):
            out["etiqueta_anatel"] = desc
            a = desc_node.select_one("a[href]")
            out["etiqueta_pdf"] = a["href"] if a else None
        elif titulo.lower().startswith("documento"):
            a = desc_node.select_one("a[href]")
            out["anexo_pdf"] = a["href"] if a else None

    return out


PARCELADO_RE = re.compile(r"R\$\s*(\d{1,2})\s*x\s*([\d\.]*\d+(?:,\d{2})?)", re.I)


def _to_float(v):
    try:
        return float(v.replace(".", "").replace(",", "."))
    except (ValueError, AttributeError):
        return None


def parse_preco(s, periodicidade):
    """Retorna (preco_mensal, parcelas).

    Trata os dois formatos usados pela TIM no modal:
      'R$12x20,00/mês'  -> (20.00, 12)
      'R$45,00/mês'     -> (45.00, 1)
    """
    if not s:
        return None, (12 if periodicidade == "anual" else 1)

    m = PARCELADO_RE.search(s)
    if m:
        return _to_float(m.group(2)), int(m.group(1))

    m = re.search(r"(\d+)\s*x\s*R\$\s*([\d\.]*\d+(?:,\d{2})?)", s, re.I)
    if m:
        return _to_float(m.group(2)), int(m.group(1))

    m = PRICE_RE.search(s)
    preco = _to_float(m.group(1)) if m else None
    return preco, (12 if periodicidade == "anual" else 1)


def parse_fit(html: str, uf: str, data_coleta: str) -> list:
    """Extrai as ofertas TIM Controle Fit aplicaveis a UF informada."""
    soup = BeautifulSoup(html, "html.parser")
    settings = parse_drupal_settings(soup)
    ddds = ddds_da_uf(settings, uf)

    html_tag = soup.find("html")
    state_attr = html_tag.get("state") if html_tag else None
    if state_attr and state_attr != uf:
        log.warning("[%s] html state=%s difere da UF solicitada", uf, state_attr)

    registros = []
    for tab in soup.select("tim-tab[regionalization-toggle]"):
        ufs_tab = [u.strip() for u in tab.get("regionalization-toggle", "").split(",")]
        if uf not in ufs_tab:
            continue

        aba = txt(tab.find("span", attrs={"slot": "title"}))
        if "plano" not in aba.lower():            # ignora "Serviços avulsos"/"Parcerias"
            continue
        periodicidade = "anual" if "anual" in aba.lower() else "mensal"

        for card in tab.select("tim-carousel-article-content"):
            nome = txt(card.find(attrs={"slot": "secondary"}))
            descricao = txt(card.find(attrs={"slot": "title"}))
            if not nome:
                continue

            modal_id, checkout = None, None
            for a in card.select("a"):
                if a.get("data-modal-open"):
                    modal_id = a["data-modal-open"]
                href = a.get("href") or a.get("link") or ""
                if "lojavirtualtim" in href:
                    checkout = href

            sku = None
            if checkout:
                m = SKU_RE.search(checkout)
                sku = m.group(1) if m else None

            modal = parse_modal(soup, modal_id) if modal_id else {}

            franquia_txt = modal.get("franquia_modal") or descricao
            gb = GB_RE.search(franquia_txt or "")
            gb_mes = int(gb.group(1)) if gb else None

            preco_txt = modal.get("preco_modal") or descricao
            preco, parcelas = parse_preco(preco_txt, periodicidade)

            registros.append({
                "operadora": "TIM",
                "segmento": "controle",
                "familia": "TIM Controle Fit",
                "uf": uf,
                "ddds": ddds,
                "data_coleta": data_coleta,
                "periodicidade": periodicidade,
                "nome_oferta": nome,
                "sku": sku,
                "franquia_gb_mes": gb_mes,
                "franquia_gb_ano": gb_mes * 12 if (gb_mes and periodicidade == "anual") else None,
                "preco_mensal": preco,
                "parcelas": parcelas,
                "preco_total_periodo": round(preco * parcelas, 2) if preco else None,
                "forma_pagamento": "cartao_de_credito",
                "franquia_texto": franquia_txt,
                "preco_texto": preco_txt,
                "descricao_card": descricao,
                "composicao_internet": modal.get("beneficios", {}).get("Pacote de internet"),
                "servicos_inclusos": modal.get("servicos_inclusos", []),
                "beneficios": modal.get("beneficios", {}),
                "etiqueta_anatel": modal.get("etiqueta_anatel"),
                "etiqueta_pdf": modal.get("etiqueta_pdf"),
                "anexo_pdf": modal.get("anexo_pdf"),
                "url_checkout": checkout or modal.get("cta_modal"),
                "modal_id": modal_id,
                "regionalizacao_toggle": ufs_tab,
                "url_origem": BASE_URL.format(uf=uf),
            })

    return registros


# --------------------------------------------------------------------------
# Persistencia
# --------------------------------------------------------------------------
CSV_COLS = [
    "operadora", "segmento", "familia", "uf", "ddds", "data_coleta", "periodicidade",
    "nome_oferta", "sku", "franquia_gb_mes", "franquia_gb_ano", "preco_mensal",
    "parcelas", "preco_total_periodo", "forma_pagamento", "composicao_internet",
    "servicos_inclusos", "etiqueta_anatel", "url_checkout", "url_origem",
]


def salvar(registros, outdir, data_coleta):
    os.makedirs(outdir, exist_ok=True)
    base = f"tim_controle_fit_{data_coleta}"
    jpath = os.path.join(outdir, base + ".json")
    cpath = os.path.join(outdir, base + ".csv")

    with open(jpath, "w", encoding="utf-8") as f:
        json.dump(registros, f, ensure_ascii=False, indent=2)

    with open(cpath, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLS, extrasaction="ignore")
        w.writeheader()
        for r in registros:
            row = dict(r)
            row["ddds"] = "|".join(map(str, r.get("ddds") or []))
            row["servicos_inclusos"] = "|".join(r.get("servicos_inclusos") or [])
            w.writerow(row)

    return jpath, cpath


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Scraper TIM Controle Fit por UF")
    ap.add_argument("--ufs", default="all", help="all ou lista: sp,rj,ce")
    ap.add_argument("--out", default="./operadoras/tim/output", help="diretorio de saida")
    ap.add_argument("--delay", type=float, default=2.5, help="delay medio entre requests (s)")
    ap.add_argument("--from-file", help="HTML local (modo offline de validacao)")
    args = ap.parse_args()

    ufs = UFS if args.ufs.strip().lower() == "all" else [
        u.strip().lower() for u in args.ufs.split(",") if u.strip()
    ]
    invalidas = [u for u in ufs if u not in UFS]
    if invalidas:
        sys.exit(f"UF(s) invalida(s): {invalidas}")

    data_coleta = date.today().isoformat()
    os.makedirs(args.out, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        handlers=[
            logging.FileHandler(os.path.join(args.out, f"tim_controle_fit_{data_coleta}.log"),
                                encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )

    session = None if args.from_file else build_session()
    html_local = open(args.from_file, encoding="utf-8").read() if args.from_file else None

    registros, falhas = [], []
    for i, uf in enumerate(ufs, 1):
        try:
            html = html_local if html_local else fetch_uf(session, uf)
            regs = parse_fit(html, uf, data_coleta)
            registros.extend(regs)
            log.info("[%s] %s oferta(s) Fit extraida(s) (%s/%s)", uf, len(regs), i, len(ufs))
            if not regs:
                falhas.append((uf, "nenhuma oferta encontrada"))
        except Exception as exc:                       # noqa: BLE001
            log.error("[%s] FALHOU: %s", uf, exc)
            falhas.append((uf, str(exc)))
        if session and i < len(ufs):
            time.sleep(args.delay + random.uniform(0, 1.5))

    jpath, cpath = salvar(registros, args.out, data_coleta)
    log.info("Total: %s registros | %s UF(s) com falha", len(registros), len(falhas))
    log.info("JSON: %s", jpath)
    log.info("CSV : %s", cpath)
    if falhas:
        log.warning("Falhas: %s", falhas)


if __name__ == "__main__":
    main()

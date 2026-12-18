#!/usr/bin/env python3
"""Scraper TIM Controle por UF e DDD - v2 (com visao do toggle de portabilidade).

Fonte principal: objeto `drupalSettings.ofertas` embutido no HTML.

Novidade v2: cada card do site possui o toggle "Trazer meu numero pra TIM"
(portabilidade). O proprio Drupal publica as DUAS variantes no mesmo node:

  Variante toggle OFF (padrao)            | Variante toggle ON (portabilidade)
  ----------------------------------------+-------------------------------------------
  field_titulo                (franquia)  | field_oferta_adicional
  field_preco_principal_7_1_3 (preco)     | field_preco_adicional_original
  field_layout_canvas_primeiro (botao/SKU)| field_primeiro_layout_canvas_add
  field_layout_canvas_segundo (modal)     | field_segundo_layout_canvas_add
  field_melhor_oferta                     | field_melhor_oferta_add
  rotulo do toggle: field_servicos_adicionais_dois

Cada card gera 2 registros (toggle_portabilidade = off / on) por DDD.
Se o card nao publicar o toggle, gera apenas o registro OFF (nada e inventado).

Saidas: tim_controle_<DATA>.json  e  tim_controle_<DATA>.csv  (mesma pasta/nome da v1)
        <DATA> = data de extracao (dia da execucao) no formato AAAA-MM-DD.

Nao automatiza nem contorna CAPTCHA/WAF. Se o site responder 403, use um HTML
salvo legitimamente pelo navegador com --input-html para validar o parser.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import random
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://www.tim.com.br"
PAGE_PATH = "para-voce/planos/controle"
OPERADORA = "TIM"
SEGMENTO = "Controle"

# O site separa Sao Paulo capital e interior em duas rotas comerciais.
ROTAS_REGIONAIS = [
    "ac", "al", "ap", "am", "ba", "ce", "df", "es", "go", "ma",
    "mt", "ms", "mg", "pa", "pb", "pr", "pe", "pi", "rj", "rn",
    "rs", "ro", "rr", "sc", "se", "sp", "sp-interior", "to",
]

UF_POR_ROTA = {
    "ac": "AC", "al": "AL", "ap": "AP", "am": "AM", "ba": "BA",
    "ce": "CE", "df": "DF", "es": "ES", "go": "GO", "ma": "MA",
    "mt": "MT", "ms": "MS", "mg": "MG", "pa": "PA", "pb": "PB",
    "pr": "PR", "pe": "PE", "pi": "PI", "rj": "RJ", "rn": "RN",
    "rs": "RS", "ro": "RO", "rr": "RR", "sc": "SC", "se": "SE",
    "sp": "SP", "sp-interior": "SP", "to": "TO",
}

# Capitais ficam para a segunda fase. Nesta primeira implementacao, todos os DDDs
# publicados no proprio HTML sao processados.

CSV_COLUMNS = [
    "data_extracao", "operadora", "segmento", "uf", "rota_regional",
    "regiao_nome", "ddd", "nid", "sku", "nome_oferta", "titulo_card",
    "franquia", "composicao_franquia", "preco_principal", "preco_numerico",
    "preco_adicional", "forma_pagamento", "permanencia", "tipo_plano_id",
    "filtro_oferta", "peso", "recomendado", "melhor_oferta", "beneficios",
    "outros_beneficios", "tags_ids", "regioes_publicadas", "ddds_publicados",
    "url_contratacao", "url_origem", "node_path", "hash_oferta",
    # --- v2: visao do toggle "Trazer meu numero pra TIM" ---
    "toggle_portabilidade", "toggle_label", "toggle_disponivel",
    "preco_sem_permanencia", "jornada", "sku_par", "franquia_par",
    "preco_numerico_par", "delta_franquia_gb", "delta_preco",
]

# Mapeamento de campos por variante do toggle (fonte: drupalSettings.ofertas).
VARIANT_FIELDS = {
    "off": {
        "franquia": "field_titulo",
        "preco": "field_preco_principal_7_1_3",
        "botao": "field_layout_canvas_primeiro",
        "modal": "field_layout_canvas_segundo",
        "melhor_oferta": "field_melhor_oferta",
    },
    "on": {
        "franquia": "field_oferta_adicional",
        "preco": "field_preco_adicional_original",
        "botao": "field_primeiro_layout_canvas_add",
        "modal": "field_segundo_layout_canvas_add",
        "melhor_oferta": "field_melhor_oferta_add",
    },
}
TOGGLE_LABEL_FIELD = "field_servicos_adicionais_dois"


@dataclass
class PageResult:
    route: str
    requested_url: str
    final_url: str
    status_code: int
    html: str
    source: str


def now_iso() -> str:
    brasilia_tz = timezone(timedelta(hours=-3), name="America/Sao_Paulo")
    return datetime.now(brasilia_tz).isoformat(timespec="seconds")


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    soup = BeautifulSoup(unescape(value), "html.parser")
    return " ".join(soup.get_text(" ", strip=True).split())


def first_value(obj: dict[str, Any], field: str, key: str = "value") -> str:
    values = obj.get(field) or []
    if not isinstance(values, list) or not values:
        return ""
    item = values[0]
    if isinstance(item, dict):
        return clean_text(item.get(key, ""))
    return clean_text(item)


def list_values(obj: dict[str, Any], field: str, key: str = "value") -> list[str]:
    out: list[str] = []
    for item in obj.get(field) or []:
        if isinstance(item, dict):
            value = item.get(key)
            if value is not None:
                out.append(clean_text(value))
        elif item is not None:
            out.append(clean_text(item))
    return [x for x in out if x]


def target_ids(obj: dict[str, Any], field: str) -> list[str]:
    return list_values(obj, field, "target_id")


def nested_names(obj: dict[str, Any], field: str) -> list[str]:
    names: list[str] = []
    for item in obj.get(field) or []:
        if not isinstance(item, dict):
            continue
        nested = item.get("name") or []
        for n in nested:
            if isinstance(n, dict) and n.get("value"):
                names.append(clean_text(n["value"]))
    return list(dict.fromkeys(names))


def money_number(text: str) -> str:
    match = re.search(r"R\$\s*([0-9.]+,[0-9]{2})", text or "", re.I)
    if not match:
        match = re.search(r"\b([0-9]+,[0-9]{2})\b", text or "")
    return match.group(1).replace(".", "").replace(",", ".") if match else ""


def get_drupal_settings(soup: BeautifulSoup) -> dict[str, Any]:
    script = soup.find("script", attrs={"data-drupal-selector": "drupal-settings-json"})
    if script and script.string:
        return json.loads(script.string)

    # Fallback para copias em que o atributo foi removido.
    for candidate in soup.find_all("script"):
        raw = candidate.string or candidate.get_text("", strip=False)
        if '"ofertas"' in raw and '"regions"' in raw and raw.lstrip().startswith("{"):
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                continue
    raise ValueError("Objeto drupalSettings com 'ofertas' nao encontrado no HTML")


def normalize_name(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    return "".join(c for c in value if not unicodedata.combining(c)).lower().strip()


def build_region_index(regions: dict[str, Any]) -> tuple[dict[tuple[str, str], dict[str, str]], dict[str, dict[str, str]]]:
    by_route_ddd: dict[tuple[str, str], dict[str, str]] = {}
    by_ddd: dict[str, dict[str, str]] = {}
    for region_name, mapping in (regions or {}).items():
        if not isinstance(mapping, dict):
            continue
        for route, ddds in mapping.items():
            for ddd in ddds or []:
                info = {
                    "regiao_nome": clean_text(region_name),
                    "rota_regional": str(route).lower(),
                    "uf": UF_POR_ROTA.get(str(route).lower(), str(route).upper()),
                    "ddd": str(ddd),
                }
                by_route_ddd[(str(route).lower(), str(ddd))] = info
                by_ddd.setdefault(str(ddd), info)
    return by_route_ddd, by_ddd


def parse_ddd_label(label: str, by_ddd: dict[str, dict[str, str]]) -> dict[str, str] | None:
    match = re.search(r"(.+?)\s*-\s*DDD\s*(\d{2})\b", clean_text(label), re.I)
    if not match:
        return None
    region_label, ddd = match.group(1).strip(), match.group(2)

    # DDDs brasileiros sao unicos por UF. O indice do proprio Drupal e a fonte
    # preferida para evitar erros com acentos e com "Sao Paulo Interior".
    if ddd in by_ddd:
        return dict(by_ddd[ddd])

    normalized = normalize_name(region_label)
    for route, uf in UF_POR_ROTA.items():
        if normalize_name(route.replace("-", " ")) in normalized:
            return {"regiao_nome": region_label, "rota_regional": route, "uf": uf, "ddd": ddd}
    return {"regiao_nome": region_label, "rota_regional": "", "uf": "", "ddd": ddd}


def raw_html(offer: dict[str, Any], field: str) -> str:
    """Retorna o HTML bruto de um campo (string ou lista de {'value': ...})."""
    value = offer.get(field)
    if isinstance(value, str):
        return unescape(value)
    if isinstance(value, list):
        return unescape(" ".join(str(x.get("value", "")) for x in value if isinstance(x, dict)))
    return ""


def extract_button(offer: dict[str, Any], field: str) -> tuple[str, str]:
    """Extrai (url_contratacao, sku) do botao 'Contratar' de uma variante."""
    html = raw_html(offer, field)
    url = ""
    for candidate in re.findall(r'https?://[^"\'\s<>]+', html):
        if "lojavirtualtim.com.br" in candidate or "lojaonline.tim.com.br" in candidate:
            url = candidate.replace("&amp;", "&")
            break
    sku_match = re.search(r'sku-value="([^"]+)"', html)
    sku = sku_match.group(1).strip() if sku_match else ""
    if not sku and url:
        m = re.search(r"/(PRM[0-9A-Z]+)/", url, re.I)
        sku = m.group(1).upper() if m else ""
    return url, sku


def jornada_from_url(url: str) -> str:
    if not url:
        return ""
    qs = parse_qs(urlparse(url).query)
    return ";".join(qs.get("jornada", []))


def modal_composition(modal_text: str) -> str:
    """Composicao da franquia publicada no modal: 'Seu plano com XGB : <composicao>'."""
    m = re.search(r"Seu plano com\s*[0-9]+\s*GB\s*:\s*(.+?)(?:\s+does not have a token|\s+Desconto por|\s+Pre[cç]o mensal|$)",
                  modal_text, re.I)
    return m.group(1).strip() if m else ""


def infer_payment_and_stay(text: str) -> tuple[str, str]:
    text = (text or "").lower()
    payment = ""
    if "cartão" in text or "cartao" in text:
        payment = "Cartao de credito"
    elif "fatura" in text:
        payment = "Fatura"
    stay = ""
    if "permanência de 12 meses" in text or "permanencia de 12 meses" in text:
        stay = "12 meses"
    elif "sem permanência" in text or "sem permanencia" in text:
        stay = "Sem permanencia minima"
    return payment, stay


def price_without_stay(modal_text: str) -> str:
    """Preco 'sem permanencia minima' publicado no modal, quando houver permanencia."""
    m = re.search(r"R\$\s*([0-9.]+,[0-9]{2})/m[eê]s na fatura sem perman", modal_text or "", re.I)
    return m.group(1).replace(".", "").replace(",", ".") if m else ""


def gb_number(text: str) -> float | None:
    m = re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*GB", text or "", re.I)
    return float(m.group(1).replace(",", ".")) if m else None


def fmt_delta(a: float | None, b: float | None) -> str:
    if a is None or b is None:
        return ""
    d = round(b - a, 2)
    return str(int(d)) if d == int(d) else f"{d:.2f}"


def toggle_available(offer: dict[str, Any]) -> bool:
    """Toggle existe se o card publica rotulo + franquia/preco da variante ON."""
    has_label = bool(first_value(offer, TOGGLE_LABEL_FIELD))
    has_on_data = bool(first_value(offer, VARIANT_FIELDS["on"]["franquia"])
                       or first_value(offer, VARIANT_FIELDS["on"]["preco"]))
    return has_label and has_on_data


def build_variant(offer: dict[str, Any], variant: str) -> dict[str, Any]:
    f = VARIANT_FIELDS[variant]
    modal_text = clean_text(raw_html(offer, f["modal"]))
    button_text = clean_text(raw_html(offer, f["botao"]))
    url, sku = extract_button(offer, f["botao"])
    if not url:  # fallback: link tambem aparece no modal
        url, _ = extract_button(offer, f["modal"])
    if variant == "off" and not sku:
        sku = first_value(offer, "field_sku")
    if variant == "off" and not url and sku:
        url = f"https://lojavirtualtim.com.br/{sku}/flash-sales"
    price_text = first_value(offer, f["preco"])
    if variant == "off" and not price_text:
        card_price = first_value(offer, "field_preco_card_oferta")
        price_text = f"R$ {card_price}/mes" if card_price else ""
    if variant == "off":
        composition = first_value(offer, "field_information_text") or modal_composition(modal_text)
    else:
        composition = modal_composition(modal_text)
    payment, stay = infer_payment_and_stay(button_text + " " + modal_text)
    return {
        "franquia": first_value(offer, f["franquia"]),
        "composicao_franquia": composition,
        "preco_principal": price_text,
        "preco_numerico": money_number(price_text),
        "preco_sem_permanencia": price_without_stay(modal_text),
        "forma_pagamento": payment,
        "permanencia": stay,
        "melhor_oferta": first_value(offer, f["melhor_oferta"]),
        "sku": sku,
        "url_contratacao": url,
        "jornada": jornada_from_url(url),
    }


def offer_hash(record: dict[str, Any]) -> str:
    basis = "|".join(str(record.get(k, "")) for k in (
        "nid", "sku", "nome_oferta", "franquia", "preco_principal", "ddd", "toggle_portabilidade"
    ))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


def parse_page(page: PageResult, extraction_date: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    soup = BeautifulSoup(page.html, "html.parser")
    settings = get_drupal_settings(soup)
    regions = settings.get("regions") or {}
    offers = settings.get("ofertas") or []
    _, by_ddd = build_region_index(regions)

    html_state = (soup.html.get("state") if soup.html else "") or settings.get("selectedState") or page.route
    html_ddds = [x.strip() for x in ((soup.html.get("ddd") if soup.html else "") or "").split(",") if x.strip()]

    rows: list[dict[str, Any]] = []
    detailed_offers: list[dict[str, Any]] = []

    for offer in offers:
        if not isinstance(offer, dict):
            continue
        nid = first_value(offer, "nid")
        ddd_labels = list_values(offer, "field_oferta_ddd")
        offer_regions = target_ids(offer, "field_regioes")
        normalized_ddds = [x for x in (parse_ddd_label(v, by_ddd) for v in ddd_labels) if x]
        # Se uma oferta nao trouxer field_oferta_ddd, limita aos DDDs da pagina.
        if not normalized_ddds:
            normalized_ddds = [by_ddd[d] for d in html_ddds if d in by_ddd]

        common = {
            "data_extracao": extraction_date,
            "operadora": OPERADORA,
            "segmento": SEGMENTO,
            "nid": nid,
            "nome_oferta": first_value(offer, "field_nome_da_oferta") or first_value(offer, "field_subtitle"),
            "titulo_card": first_value(offer, "title"),
            "preco_adicional": first_value(offer, "field_preco_adicional_original"),
            "tipo_plano_id": ";".join(target_ids(offer, "field_tipo_de_plano")),
            "filtro_oferta": ";".join(list_values(offer, "field_filtro")),
            "peso": first_value(offer, "field_peso"),
            "recomendado": first_value(offer, "field_recomendado"),
            "beneficios": ";".join(nested_names(offer, "field_beneficios") + nested_names(offer, "field_beneficios_destaque")),
            "outros_beneficios": ";".join(nested_names(offer, "field_outros_beneficios")),
            "tags_ids": ";".join(target_ids(offer, "field_tag")),
            "regioes_publicadas": ";".join(offer_regions),
            "ddds_publicados": ";".join(x.get("ddd", "") for x in normalized_ddds),
            "url_origem": page.final_url or page.requested_url,
            "node_path": f"/{first_value(offer, 'langcode')}/node/{nid}" if nid else "",
            "toggle_label": first_value(offer, TOGGLE_LABEL_FIELD),
        }

        has_toggle = toggle_available(offer)
        variants: dict[str, dict[str, Any]] = {"off": build_variant(offer, "off")}
        if has_toggle:
            variants["on"] = build_variant(offer, "on")
            # field_melhor_oferta_add vem vazio, mas o site mantem o selo "Melhor oferta"
            # no card com o toggle ligado (validado em print). Herda o selo do OFF.
            if not variants["on"]["melhor_oferta"]:
                variants["on"]["melhor_oferta"] = variants["off"]["melhor_oferta"]

        # Campos de pareamento OFF <-> ON (para comparar sem join posterior).
        if has_toggle:
            off, on = variants["off"], variants["on"]
            delta_gb = fmt_delta(gb_number(off["franquia"]), gb_number(on["franquia"]))
            delta_price = fmt_delta(
                float(off["preco_numerico"]) if off["preco_numerico"] else None,
                float(on["preco_numerico"]) if on["preco_numerico"] else None,
            )
            off.update({"sku_par": on["sku"], "franquia_par": on["franquia"], "preco_numerico_par": on["preco_numerico"]})
            on.update({"sku_par": off["sku"], "franquia_par": off["franquia"], "preco_numerico_par": off["preco_numerico"]})
            for v in (off, on):  # delta sempre = ON - OFF
                v["delta_franquia_gb"] = delta_gb
                v["delta_preco"] = delta_price

        variant_records: dict[str, dict[str, Any]] = {}
        for name, data in variants.items():
            base = dict(common)
            base.update(data)
            base["toggle_portabilidade"] = name
            base["toggle_disponivel"] = "1" if has_toggle else "0"
            variant_records[name] = base
            for location in normalized_ddds:
                row = dict(base)
                row.update(location)
                row["hash_oferta"] = offer_hash(row)
                rows.append(row)

        detailed_offers.append({
            "campos_tratados": variant_records,
            "ddds": normalized_ddds,
            "raw": offer,
        })

    page_meta = {
        "rota_solicitada": page.route,
        "uf_html": str(html_state).upper(),
        "ddds_html": html_ddds,
        "url_solicitada": page.requested_url,
        "url_final": page.final_url,
        "status_http": page.status_code,
        "fonte": page.source,
        "quantidade_ofertas_drupal": len(offers),
        "quantidade_ofertas_com_toggle": sum(1 for o in detailed_offers if "on" in o["campos_tratados"]),
        "quantidade_linhas_expandidas": len(rows),
        "ofertas": detailed_offers,
    }
    return rows, page_meta


def build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        status=3,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        respect_retry_after_header=True,
    )
    session.mount("https://", HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10))
    session.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9",
        "User-Agent": "Mozilla/5.0 (compatible; TIMOfferResearch/1.0)",
        "Connection": "keep-alive",
    })
    return session


def fetch_page(session: requests.Session, route: str, timeout: int) -> PageResult:
    url = f"{BASE_URL}/{route}/{PAGE_PATH}"
    response = session.get(url, timeout=timeout, allow_redirects=True)
    if response.status_code != 200:
        raise RuntimeError(f"HTTP {response.status_code} para {url}; resposta nao utilizavel")
    if "html" not in (response.headers.get("Content-Type") or "").lower():
        raise RuntimeError(f"Content-Type inesperado para {url}: {response.headers.get('Content-Type')}")
    return PageResult(route, url, response.url, response.status_code, response.text, "rede")


def deduplicate_rows(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    chosen: dict[tuple[str, ...], dict[str, Any]] = {}
    for row in rows:
        key = (
            str(row.get("nid", "")), str(row.get("sku", "")),
            str(row.get("ddd", "")), str(row.get("preco_principal", "")),
            str(row.get("toggle_portabilidade", "")),
        )
        current = chosen.get(key)
        # Mantem o registro cuja rota de origem coincide com a rota do DDD.
        if current is None or row.get("rota_regional") in row.get("url_origem", ""):
            chosen[key] = row
    return sorted(chosen.values(), key=lambda r: (
        r.get("uf", ""), int(r.get("ddd") or 0), r.get("nome_oferta", ""), r.get("nid", ""),
        r.get("toggle_portabilidade", ""),
    ))


def write_outputs(output_dir: Path, rows: list[dict[str, Any]], pages: list[dict[str, Any]], extraction_date: str) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)

    # <DATA> do nome dos arquivos = dia da execução (parte AAAA-MM-DD do
    # extraction_date, que já é o timestamp capturado no início da execução).
    date_tag = extraction_date[:10]
    json_path = output_dir / f"tim_controle_{date_tag}.json"
    csv_path = output_dir / f"tim_controle_{date_tag}.csv"

    payload = {
        "metadata": {
            "data_extracao": extraction_date,
            "operadora": OPERADORA,
            "segmento": SEGMENTO,
            "quantidade_paginas": len(pages),
            "quantidade_registros_csv": len(rows),
            "criterio_linha_csv": "uma linha por oferta x DDD x toggle_portabilidade (off/on)",
            "versao_scraper": "v2",
            "fonte_principal": "drupalSettings.ofertas embutido no HTML",
        },
        "paginas": pages,
        "registros_tratados": rows,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    with csv_path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=CSV_COLUMNS, extrasaction="ignore", delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
    return json_path, csv_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extrai ofertas TIM Controle por UF e DDD (v2: toggle portabilidade)")
    parser.add_argument("--output-dir", default="output", help="Diretorio de saida")
    parser.add_argument("--routes", nargs="*", default=ROTAS_REGIONAIS, help="Rotas regionais a consultar")
    parser.add_argument("--timeout", type=int, default=40, help="Timeout HTTP em segundos")
    parser.add_argument("--delay-min", type=float, default=1.0, help="Espera minima entre paginas")
    parser.add_argument("--delay-max", type=float, default=2.5, help="Espera maxima entre paginas")
    parser.add_argument("--input-html", help="HTML local para testar o parser sem acessar a rede")
    parser.add_argument("--fail-fast", action="store_true", help="Interrompe na primeira falha")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    extraction_date = now_iso()
    all_rows: list[dict[str, Any]] = []
    pages: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    if args.input_html:
        path = Path(args.input_html)
        html = path.read_text(encoding="utf-8", errors="replace")
        soup = BeautifulSoup(html, "html.parser")
        route = ((soup.html.get("state") if soup.html else "") or "local").lower()
        page = PageResult(route, str(path.resolve()), str(path.resolve()), 200, html, "arquivo_local")
        rows, meta = parse_page(page, extraction_date)
        all_rows.extend(rows)
        pages.append(meta)
    else:
        invalid = [r for r in args.routes if r not in ROTAS_REGIONAIS]
        if invalid:
            raise ValueError(f"Rotas invalidas: {invalid}")
        session = build_session()
        for index, route in enumerate(args.routes, 1):
            logging.info("[%d/%d] Consultando rota %s", index, len(args.routes), route)
            try:
                page = fetch_page(session, route, args.timeout)
                rows, meta = parse_page(page, extraction_date)
                all_rows.extend(rows)
                pages.append(meta)
                logging.info("Rota %s: %d ofertas (%d com toggle) e %d combinacoes oferta x DDD x toggle", route,
                             meta["quantidade_ofertas_drupal"], meta["quantidade_ofertas_com_toggle"], len(rows))
            except Exception as exc:
                logging.error("Falha na rota %s: %s", route, exc)
                errors.append({"rota": route, "erro": str(exc)})
                if args.fail_fast:
                    raise
            if index < len(args.routes):
                time.sleep(random.uniform(args.delay_min, args.delay_max))

    rows = deduplicate_rows(all_rows)
    if errors:
        pages.append({"erros": errors})
    if not rows:
        logging.error("Nenhum registro foi extraido; arquivos finais nao foram gerados")
        return 2

    json_path, csv_path = write_outputs(Path(args.output_dir), rows, pages, extraction_date)
    logging.info("Concluido: %d registros tratados", len(rows))
    logging.info("JSON: %s", json_path)
    logging.info("CSV: %s", csv_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

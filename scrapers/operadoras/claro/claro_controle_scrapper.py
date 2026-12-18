#!/usr/bin/env python3
"""Extrai somente ofertas Claro Controle visiveis no frontend.

A API /api/catalog pode devolver cards mantidos no CMS, inclusive cards fora da
janela de agendamento. Este scraper aplica a regra de visibilidade temporal no
card e nos componentes internos antes de salvar os dados.

Saidas (com <DATA> = dia da execução, formato AAAA-MM-DD):
  - claro_controle_frontend_<DATA>.json  -> RESPOSTA QUE VALE: exatamente o que
                                            o cliente ve no front do site.
  - claro_controle_frontend_<DATA>.csv   -> mesma base, achatada para planilha.
  - claro_controle_erros_<DATA>.json     -> falhas por localidade.
  - claro_controle_resumo_<DATA>.json    -> metricas da execução.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import logging
import os
import random
import re
import time
import unicodedata
from datetime import datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

API_URL = "https://www.claro.com.br/api/catalog"
REFERER = "https://www.claro.com.br/celular/controle"
TZ = ZoneInfo("America/Sao_Paulo")

# Data de extração (capturada uma vez no início da execução, no fuso de Brasília).
# Usada no NOME de todos os arquivos de saída (JSON/CSV).
DATA_EXTRACAO = datetime.now(TZ).strftime("%Y-%m-%d")

DEFAULT_UUIDS = [
    "f7c63920-bcfc-4414-9c92-11b156576381",
    "e004b786-fb03-4a33-bfc0-4c549abd782e",
    "11246cd0-7314-4450-a9d3-407e279d2390",
    "6e9ce9da-459c-49da-8f04-2122b97eb78b",
    "6fe1ea65-c500-430c-8e07-bc3d18b7bec8",
    "c90df6ef-e83f-491a-8c8f-f233ec8d8520",
]


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[dict[str, str]] = []
        self.href: str | None = None
        self.anchor: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"p", "div", "br", "li", "ul", "ol"}:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("- ")
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.anchor = []

    def handle_endtag(self, tag: str) -> None:
        if tag in {"p", "div", "li", "ul", "ol"}:
            self.parts.append("\n")
        if tag == "a" and self.href:
            self.links.append({"texto": clean("".join(self.anchor)) or "", "url": self.href})
            self.href = None
            self.anchor = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)
        if self.href:
            self.anchor.append(data)


def clean(value: Any) -> str | None:
    if value is None:
        return None
    text = html.unescape(str(value)).replace("\u200b", "").replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text or None


def html_text(value: Any) -> tuple[str | None, list[dict[str, str]]]:
    if not isinstance(value, str) or not value.strip():
        return clean(value), []
    parser = TextExtractor()
    try:
        parser.feed(value)
        parser.close()
        return clean("".join(parser.parts)), unique(parser.links)
    except Exception:
        return clean(re.sub(r"<[^>]+>", " ", value)), []


def norm(value: Any) -> str:
    text = unicodedata.normalize("NFKD", clean(value) or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def unique(values: Iterable[Any]) -> list[Any]:
    out, seen = [], set()
    for value in values:
        if value in (None, "", [], {}):
            continue
        key = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        if key not in seen:
            seen.add(key)
            out.append(value)
    return out


def walk(value: Any) -> Iterable[Any]:
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).replace(tzinfo=TZ)
        except ValueError:
            pass
    return None


def schedule_status(scheduling: Any, now: datetime) -> dict[str, Any]:
    obj = scheduling if isinstance(scheduling, dict) else {}
    start = parse_datetime(obj.get("datetimeStart"))
    end = parse_datetime(obj.get("datetimeEnd"))
    if start and now < start:
        status = "agendada"
    elif end and now > end:
        status = "encerrada_no_cms"
    elif start or end:
        status = "vigente_no_cms"
    else:
        status = "sem_periodo"
    return {
        "status": status,
        "visivel_frontend": not ((start and now < start) or (end and now > end)),
        "inicio": start.isoformat() if start else None,
        "fim": end.isoformat() if end else None,
        "raw": obj or None,
    }


def visible(scheduling: Any, now: datetime) -> bool:
    """Regra observada no frontend: sem periodo ou dentro da janela."""
    return bool(schedule_status(scheduling, now)["visivel_frontend"])


def first_text(value: Any) -> str | None:
    if isinstance(value, dict):
        return clean(value.get("children") or value.get("text") or value.get("value"))
    return clean(value)


def parse_price(value: Any) -> str | None:
    text = clean(value)
    if not text:
        return None
    match = re.search(r"\d[\d.]*,\d{2}|\d+(?:\.\d{2})?", text)
    if not match:
        return text
    raw = match.group(0)
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    try:
        return f"{Decimal(raw):.2f}"
    except InvalidOperation:
        return text


def offer_id(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    return (parse_qs(urlparse(url).query).get("offerPlanId") or [None])[0]


def brands(group: Any) -> list[dict[str, Any]]:
    if not isinstance(group, dict):
        return []
    return unique({
        "nome": clean(item.get("alt")),
        "icone_url": clean(item.get("src")),
        "visivel": item.get("sVisible"),
    } for item in group.get("brandGroup") or [] if isinstance(item, dict))


def details(items: Any, section: str | None = None) -> list[dict[str, Any]]:
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        current_section = clean(item.get("title")) or section
        if isinstance(item.get("detail"), list):
            out.extend(details(item["detail"], current_section))
            out.append({
                "secao": current_section,
                "label": current_section,
                "descricao": clean(item.get("description")),
                "valor": None,
                "icone": clean(item.get("icon")),
                "apps": [],
            })
            continue
        group = item.get("group") if isinstance(item.get("group"), dict) else {}
        out.append({
            "secao": current_section,
            "label": clean(item.get("label")),
            "descricao": clean(item.get("description")),
            "valor": clean(group.get("value")),
            "icone": clean(group.get("icon") or item.get("icon")),
            "apps": brands(group),
        })
    return unique(out)


def allowances(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out = {"uso_livre": [], "redes_sociais_apps": [], "bonus": [], "outros": []}
    for item in items:
        if not item.get("valor"):
            continue
        label = norm(item.get("label"))
        entry = {"label": item.get("label"), "valor": item.get("valor")}
        if "uso livre" in label and "bonus" not in label:
            bucket = "uso_livre"
        elif "rede" in label or "app" in label or "video" in label:
            bucket = "redes_sociais_apps"
        elif "bonus" in label or "especial" in label or "exclusiv" in label:
            bucket = "bonus"
        else:
            bucket = "outros"
        out[bucket].append(entry)
    return {key: unique(value) for key, value in out.items()}


def accordions(value: Any, now: datetime) -> list[dict[str, Any]]:
    out = []
    for node in walk(value):
        if not isinstance(node, dict):
            continue
        content = node.get("content")
        if not isinstance(content, dict) or content.get("component") != "accordion_item":
            continue
        if not visible(content.get("scheduling"), now):
            continue
        text_obj = content.get("text") if isinstance(content.get("text"), dict) else {}
        text, links = html_text(text_obj.get("content"))
        out.append({
            "titulo": clean(content.get("title")),
            "texto": text,
            "links": links,
            "nome_cms": clean(node.get("name")),
            "uuid": clean(node.get("uuid")),
            "slug": clean(node.get("slug")),
            "full_slug": clean(node.get("full_slug")),
            "versao": clean(node.get("version")),
            "atualizado_em": clean(node.get("updated_at")),
            "agendamento": schedule_status(content.get("scheduling"), now),
        })
    return unique(out)


def actions(card: dict[str, Any], now: datetime) -> list[dict[str, Any]]:
    out = []
    for index, action in enumerate(card.get("actions") or [], 1):
        if not isinstance(action, dict):
            continue
        price = action.get("price") if isinstance(action.get("price"), dict) else {}
        item = {
            "indice": index,
            "uid": clean(action.get("_uid")),
            "condicao": clean(action.get("condition")),
            "nome_variante": clean(action.get("radioValue")),
            "preco": {
                "valor": parse_price(price.get("price")),
                "prefixo": clean(price.get("prefix")),
                "periodo": clean(price.get("period")),
                "sufixo": clean(price.get("suffix")),
                "raw": price.get("price"),
            },
            "links": [],
            "botoes": [],
        }
        for source, target in (("link", "links"), ("button", "botoes")):
            for button in action.get(source) or []:
                if not isinstance(button, dict) or not visible(button.get("scheduling"), now):
                    continue
                url = button.get("url")
                if isinstance(url, dict):
                    url = url.get("url") or url.get("cached_url")
                item[target].append({
                    "label": clean(button.get("label")),
                    "url": clean(url),
                    "offer_plan_id": offer_id(url),
                    "access_text": clean(button.get("accessText")),
                    "label_gtm": clean(button.get("labelGTM")),
                    "is_modal": button.get("isModal"),
                })
        out.append(item)
    return out


def is_control(card: dict[str, Any]) -> bool:
    return "controle" in norm(json.dumps(card, ensure_ascii=False))


def normalize_card(card: dict[str, Any], city: dict[str, Any], meta: dict[str, Any], now: datetime) -> dict[str, Any]:
    card_details = details(card.get("detail"))
    apps = unique(app for item in card_details for app in item.get("apps", []))
    chips = unique({
        "texto": clean(item.get("children")),
        "icone": clean(item.get("icon")),
        "cor": clean(item.get("color")),
    } for item in card.get("chips") or [] if isinstance(item, dict))
    picker = card.get("products_filter") if isinstance(card.get("products_filter"), dict) else {}
    products = unique({
        "id": clean(item.get("id")),
        "nome": clean(item.get("name")),
        "categoria": clean(item.get("category")),
    } for item in picker.get("items") or [] if isinstance(item, dict))

    return {
        "localidade": city,
        "consulta": meta,
        "uid_plano": clean(card.get("_uid")),
        "tipo_oferta": "controle_multi" if card.get("multi") else "controle",
        "nome_exibido": first_text(card.get("heading")) or first_text(card.get("context")),
        "descricao": first_text(card.get("description")),
        "contexto": first_text(card.get("context")),
        "multi": bool(card.get("multi")),
        "chips": chips,
        "countdown": card.get("countdown"),
        "agendamento_card": schedule_status(card.get("scheduling"), now),
        "detalhes": card_details,
        "franquias_classificadas": allowances(card_details),
        "aplicativos": apps,
        "acoes": actions(card, now),
        "acordeoes": accordions(card, now),
        "produtos_combo": products,
        "catalogo": card.get("catalog"),
        "has_catalog": card.get("hasCatalog"),
        "imagem": card.get("image"),
    }


def make_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(total=4, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=frozenset(["GET"]), respect_retry_after_header=True)
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers.update({
        "Accept": "application/json, text/plain, */*",
        "Referer": REFERER,
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140.0.0.0 Safari/537.36",
        "Accept-Language": "pt-BR,pt;q=0.9",
    })
    return session


def load_cities(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for uf_key, items in payload.items():
        state = uf_key.rsplit("-", 1)[-1].upper()
        for item in items:
            code = clean(item.get("code"))
            name = clean(item.get("name"))
            if not code or not name:
                continue
            suffix = f"-{state.lower()}"
            slug = code[:-len(suffix)] if code.lower().endswith(suffix) else code.rsplit("-", 1)[0]
            out.append({"estado": state, "cidade": name, "city_slug": slug,
                        "ibge_code": item.get("ibgeCode"), "code_original": code})
    return out


def atomic_json(path: Path, value: Any) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    try:
        with temp.open("w", encoding="utf-8") as file:
            json.dump(value, file, ensure_ascii=False, separators=(",", ":"))
        os.replace(temp, path)
    except Exception:
        if temp.exists():
            temp.unlink(missing_ok=True)
        raise


def write_csv(path: Path, records: list[dict[str, Any]]) -> None:
    rows = []
    for record in records:
        for action in record.get("acoes") or [{}]:
            price = action.get("preco") or {}
            buttons = action.get("botoes") or []
            rows.append({
                "estado": record["localidade"]["estado"],
                "cidade": record["localidade"]["cidade"],
                "ibge_code": record["localidade"].get("ibge_code"),
                "uid_plano": record.get("uid_plano"),
                "tipo_oferta": record.get("tipo_oferta"),
                "nome_exibido": record.get("nome_exibido"),
                "descricao": record.get("descricao"),
                "variante": action.get("nome_variante"),
                "preco": price.get("valor"),
                "prefixo_preco": price.get("prefixo"),
                "franquias": json.dumps(record.get("franquias_classificadas"), ensure_ascii=False),
                "aplicativos": " | ".join(unique(x.get("nome") for x in record.get("aplicativos", []))),
                "chips": " | ".join(unique(x.get("texto") for x in record.get("chips", []))),
                "offer_plan_ids": " | ".join(unique(x.get("offer_plan_id") for x in buttons)),
                "urls_contratacao": " | ".join(unique(x.get("url") for x in buttons)),
            })
    fields = list(rows[0]) if rows else ["estado", "cidade", "uid_plano"]
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Extrai ofertas Claro Controle visiveis no frontend.")
    parser.add_argument("--input", default="capitais_claro_brasil.json")
    parser.add_argument("--output-dir", default=".")
    parser.add_argument("--delay", type=float, default=0.8)
    parser.add_argument("--jitter", type=float, default=0.4)
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--uuids", default=",".join(DEFAULT_UUIDS))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    cities = load_cities(Path(args.input))
    if args.limit:
        cities = cities[:args.limit]
    uuids = [x.strip() for x in args.uuids.split(",") if x.strip()]
    session = make_session()
    now = datetime.now(TZ)
    started = time.time()
    records, errors = [], []
    received = hidden = non_control = 0

    logging.info("Iniciando consulta de %d cidades e %d UUIDs.", len(cities), len(uuids))
    for position, city in enumerate(cities, 1):
        logging.info("[%d/%d] %s/%s", position, len(cities), city["cidade"], city["estado"])
        params = {"state": city["estado"], "city": city["city_slug"], "environment": "public",
                  "component": "card_360", "uuids": ",".join(uuids), "editMode": "false"}
        try:
            response = session.get(API_URL, params=params, timeout=(10, args.timeout))
            response.raise_for_status()
            cards = response.json().get("data", [])
            received += len(cards)
            meta = {"url": response.url, "consultado_em": datetime.now(TZ).isoformat(),
                    "status_http": response.status_code, "cards_recebidos": len(cards)}
            visible_count = 0
            for card in cards:
                if not isinstance(card, dict):
                    continue
                # Filtro principal: replica a janela temporal usada pelo frontend.
                if not visible(card.get("scheduling"), now):
                    hidden += 1
                    continue
                if not is_control(card):
                    non_control += 1
                    continue
                records.append(normalize_card(card, city, meta, now))
                visible_count += 1
            logging.info("  -> %d card(s) visivel(is) no frontend.", visible_count)
        except Exception as exc:
            logging.error("Falha em %s/%s: %s", city["cidade"], city["estado"], exc)
            errors.append({"localidade": city, "tipo": type(exc).__name__, "mensagem": str(exc)})
        if position < len(cities):
            time.sleep(max(0, args.delay + random.uniform(0, args.jitter)))

    # Nomes de saida com a data da execução (DATA_EXTRACAO = AAAA-MM-DD).
    # O arquivo _frontend_ é a resposta que vale: reflete o que o cliente ve no site.
    atomic_json(output / f"claro_controle_frontend_{DATA_EXTRACAO}.json", records)
    atomic_json(output / f"claro_controle_erros_{DATA_EXTRACAO}.json", errors)
    write_csv(output / f"claro_controle_frontend_{DATA_EXTRACAO}.csv", records)
    summary = {
        "data_extracao": DATA_EXTRACAO,
        "gerado_em": datetime.now(TZ).isoformat(),
        "duracao_segundos": round(time.time() - started, 2),
        "cidades": len(cities),
        "cards_recebidos_api": received,
        "cards_ocultos_por_agendamento": hidden,
        "cards_nao_controle": non_control,
        "cards_frontend_salvos": len(records),
        "erros": len(errors),
        "uuids": uuids,
    }
    atomic_json(output / f"claro_controle_resumo_{DATA_EXTRACAO}.json", summary)
    logging.info("Concluido: %d cards visiveis salvos; %d ocultos por agendamento.", len(records), hidden)


if __name__ == "__main__":
    main()

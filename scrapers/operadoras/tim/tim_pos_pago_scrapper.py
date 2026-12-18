#!/usr/bin/env python3
"""Scraper TIM Pos-Pago: TIM Black e TIM Black Familia.

Extrai `drupalSettings.ofertas` do HTML, preserva o objeto bruto no JSON e
expande cada oferta para todos os DDDs publicados no card. Gera um CSV tratado
com uma linha por produto x oferta x DDD.

v2: visao do toggle "Trazer meu numero pra TIM" (portabilidade). O Drupal publica
as duas variantes no mesmo node; cada card com toggle gera 2 linhas por DDD
(toggle_portabilidade = off / on). Cards sem toggle (ex.: Express, Familia Plus/VIP)
geram so OFF. Flag de exibicao do toggle: field_precos_adicionais == "1".
  OFF: field_titulo | field_preco_principal_7_1_3 | field_layout_canvas_primeiro/segundo
  ON : field_oferta_adicional | field_preco_adicional_original | field_primeiro/segundo_layout_canvas_add
Saidas: tim_pos_pago_<DATA>.json  e  tim_pos_pago_<DATA>.csv
        <DATA> = data de extração (dia da execução) no formato AAAA-MM-DD.
        A data de extração também é gravada em cada registro (coluna
        'data_extracao') e nos metadados do JSON.
"""
from __future__ import annotations

import argparse, csv, hashlib, json, logging, random, re, sys, time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from html import unescape
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://www.tim.com.br"
OPERADORA = "TIM"
SEGMENTO = "Pos-pago"
ROTAS = ["ac","al","ap","am","ba","ce","df","es","go","ma","mt","ms","mg","pa","pb","pr","pe","pi","rj","rn","rs","ro","rr","sc","se","sp","sp-interior","to"]
UF_POR_ROTA = {"ac":"AC","al":"AL","ap":"AP","am":"AM","ba":"BA","ce":"CE","df":"DF","es":"ES","go":"GO","ma":"MA","mt":"MT","ms":"MS","mg":"MG","pa":"PA","pb":"PB","pr":"PR","pe":"PE","pi":"PI","rj":"RJ","rn":"RN","rs":"RS","ro":"RO","rr":"RR","sc":"SC","se":"SE","sp":"SP","sp-interior":"SP","to":"TO"}
PRODUTOS = {
    "regular": {"produto":"TIM Black", "subsegmento":"Pos-pago individual", "path":"para-voce/planos/pos-pago/tim-black"},
    "familia": {"produto":"TIM Black Familia", "subsegmento":"Pos-pago familia", "path":"para-voce/planos/pos-pago/tim-black-familia"},
}
CSV_COLS = [
 "data_extracao","operadora","segmento","subsegmento","produto","uf","rota_regional","regiao_nome","ddd",
 "nid","sku","nome_oferta","titulo_card","franquia","composicao_franquia",
 "preco_card_original","preco_card","preco_principal","preco_numerico",
 "quantidade_precos_detectados","preco_1","tipo_preco_1","contexto_preco_1",
 "preco_2","tipo_preco_2","contexto_preco_2","preco_por_pessoa","preco_por_pessoa_numerico",
 "preco_total","preco_total_numerico","fonte_preco","confianca_preco","validacao_preco_familia",
 "diferenca_calculo_familia","precos_detectados_json","preco_adicional","forma_pagamento","permanencia",
 "dependentes","quantidade_pessoas","tipo_plano_id","filtro_oferta","peso","recomendado","melhor_oferta",
 "beneficios","outros_beneficios","uso_ilimitado_ids","contratacao_ids","tags_ids","regioes_publicadas",
 "ddds_publicados","url_contratacao","url_origem","node_path","hash_oferta","alertas_qualidade",
 # --- v2: toggle portabilidade ---
 "toggle_portabilidade","toggle_label","toggle_disponivel","preco_sem_permanencia","jornada",
 "sku_par","franquia_par","preco_numerico_par","delta_franquia_gb","delta_preco"
]
TOGGLE_LABEL_FIELD = "field_servicos_adicionais_dois"
TOGGLE_FLAG_FIELD = "field_precos_adicionais"  # "1" = card exibe o toggle de portabilidade

@dataclass
class Page:
    product_key: str; route: str; requested_url: str; final_url: str; status: int; html: str; source: str

def now_iso():
    return datetime.now(timezone(timedelta(hours=-3), name="America/Sao_Paulo")).isoformat(timespec="seconds")

def text(v: Any) -> str:
    if v is None: return ""
    return " ".join(BeautifulSoup(unescape(str(v)),"html.parser").get_text(" ",strip=True).split())

def vals(o, f, key="value"):
    out=[]
    for x in o.get(f) or []:
        if isinstance(x,dict) and x.get(key) is not None: out.append(text(x[key]))
        elif not isinstance(x,dict) and x is not None: out.append(text(x))
    return [x for x in out if x]

def one(o,f,key="value"): return (vals(o,f,key) or [""])[0]

def raw_one(o, f, key="value"):
    """Retorna o valor bruto do Drupal sem remover a estrutura HTML."""
    items = o.get(f) or []
    if not items:
        return ""
    item = items[0]
    if isinstance(item, dict):
        return str(item.get(key, "") or "")
    return str(item or "")
def ids(o,f): return vals(o,f,"target_id")
def names(o,f):
    out=[]
    for x in o.get(f) or []:
        if isinstance(x,dict):
            for n in x.get("name") or []:
                if isinstance(n,dict) and n.get("value"): out.append(text(n["value"]))
    return list(dict.fromkeys(out))

def settings(soup):
    s=soup.find("script",attrs={"data-drupal-selector":"drupal-settings-json"})
    if s and s.string: return json.loads(s.string)
    for s in soup.find_all("script"):
        raw=s.string or s.get_text("",strip=False)
        if raw and '"ofertas"' in raw and '"regions"' in raw and raw.lstrip().startswith("{"):
            try: return json.loads(raw)
            except json.JSONDecodeError: pass
    raise ValueError("drupalSettings.ofertas nao encontrado")

def region_index(regions):
    by_ddd={}
    for nome,mapping in (regions or {}).items():
        if not isinstance(mapping,dict): continue
        for route, ddds in mapping.items():
            for ddd in ddds or []:
                by_ddd[str(ddd)]={"regiao_nome":text(nome),"rota_regional":route,"uf":UF_POR_ROTA.get(route,route.upper()),"ddd":str(ddd)}
    return by_ddd

def parse_location(label, by_ddd):
    m=re.search(r"(.+?)\s*-\s*DDD\s*(\d{2})\b",text(label),re.I)
    if not m: return None
    return dict(by_ddd.get(m.group(2),{"regiao_nome":m.group(1),"rota_regional":"","uf":"","ddd":m.group(2)}))

def raw_fields(o, fields):
    out=[]
    for f in fields:
        v=o.get(f)
        if isinstance(v,str): out.append(v)
        elif isinstance(v,list): out.extend(str(x.get("value","")) for x in v if isinstance(x,dict))
    return out

def contract_url(o):
    raw=" ".join(raw_fields(o,["field_layout_canvas_segundo","field_layout_canvas_adicional","layout_canvas","field_links_botoes","field_preco_principal_7_1_3"]))
    for url in re.findall(r'https?://[^"\'\s<>]+',unescape(raw)):
        if "lojavirtualtim.com.br" in url or "lojaonline.tim.com.br" in url: return url.replace("&amp;","&")
    sku=one(o,"field_sku")
    return f"https://lojavirtualtim.com.br/{sku}/flash-sales" if sku else ""

MONEY_RE = re.compile(r"R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2}|\d+[.,]\d{2})", re.I)


def parse_money_br(raw):
    value = str(raw or "").replace("R$", "").strip()
    try:
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{2}", value):
            return Decimal(value.replace(".", "").replace(",", "."))
        if re.fullmatch(r"\d+,\d{2}", value):
            return Decimal(value.replace(",", "."))
        if re.fullmatch(r"\d+\.\d{2}", value):
            return Decimal(value)
    except InvalidOperation:
        return None
    return None


def money_br(value):
    if value is None:
        return ""
    formatted = f"{value:,.2f}"
    return formatted.replace(",", "X").replace(".", ",").replace("X", ".")


def money_numeric(value):
    return f"{value:.2f}" if value is not None else ""


def classify_price_context(context, product_key, position):
    normalized = text(context).lower()
    if "por pessoa" in normalized or "por linha" in normalized:
        return "por_pessoa", "alta"
    if "no total" in normalized or "valor total" in normalized:
        return "total_plano", "alta"
    if "na fatura" in normalized or "no cartão" in normalized or "no cartao" in normalized:
        return "mensal_plano", "alta"
    if product_key == "familia" and position == 1:
        return "por_pessoa", "media"
    if product_key == "familia" and position == 2:
        return "total_plano", "media"
    return "mensal_plano", "media"


def extract_price_candidates(raw_html, product_key):
    """Extrai preços do campo principal, preservando ordem, elemento e contexto.

    A estrutura HTML e usada antes da string achatada. Cada ocorrência recebe
    papel semântico pelo texto do próprio elemento: por pessoa, total ou mensal.
    """
    decoded = unescape(raw_html or "")
    soup = BeautifulSoup(decoded, "html.parser")
    candidates = []
    seen = set()

    # h1-h6 e p representam os blocos visuais do card. Isso evita capturar
    # preços de modal, CSS, atributos ou elementos pais duplicados.
    blocks = soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li"])
    if not blocks:
        blocks = [soup]

    for block in blocks:
        context = " ".join(block.get_text(" ", strip=True).split())
        for match in MONEY_RE.finditer(context):
            numeric = parse_money_br(match.group(1))
            if numeric is None:
                continue
            signature = (str(numeric), context)
            if signature in seen:
                continue
            seen.add(signature)
            position = len(candidates) + 1
            role, confidence = classify_price_context(context, product_key, position)
            candidates.append({
                "ordem": position,
                "valor_formatado": money_br(numeric),
                "valor_numerico": money_numeric(numeric),
                "tipo": role,
                "contexto": context,
                "elemento_html": block.name or "documento",
                "confianca": confidence,
            })

    # Fallback apenas se a estrutura não produziu preços.
    if not candidates:
        flat = " ".join(soup.get_text(" ", strip=True).split())
        for match in MONEY_RE.finditer(flat):
            numeric = parse_money_br(match.group(1))
            if numeric is None:
                continue
            position = len(candidates) + 1
            left = max(0, match.start() - 30)
            right = min(len(flat), match.end() + 60)
            context = flat[left:right]
            role, confidence = classify_price_context(context, product_key, position)
            candidates.append({
                "ordem": position,
                "valor_formatado": money_br(numeric),
                "valor_numerico": money_numeric(numeric),
                "tipo": role,
                "contexto": context,
                "elemento_html": "texto_achatado",
                "confianca": confidence,
            })

    return candidates


def price_data(o, product_key, dependents="", price_field="field_preco_principal_7_1_3", card_field="field_preco_card_oferta"):
    raw_principal = raw_one(o, price_field)
    principal = text(raw_principal)
    original_card = one(o, card_field) if card_field else ""
    alerts = []

    if not raw_principal and original_card:
        raw_principal = f"<p>R$ {original_card}/mes</p>"
        principal = text(raw_principal)
        alerts.append("preco_principal_ausente_fallback_card_original")

    candidates = extract_price_candidates(raw_principal, product_key)
    if len(candidates) > 2:
        alerts.append("mais_de_dois_precos_no_campo_principal")

    # O output principal suporta dois preços, porém todos ficam preservados no
    # JSON estruturado e em precos_detectados_json para auditoria do CSV.
    first_two = candidates[:2]
    by_person = next((x for x in candidates if x["tipo"] == "por_pessoa"), None)
    total = next((x for x in candidates if x["tipo"] == "total_plano"), None)
    monthly = next((x for x in candidates if x["tipo"] == "mensal_plano"), None)

    if product_key == "familia":
        if by_person is None and first_two:
            by_person = first_two[0]
            alerts.append("preco_por_pessoa_inferido_pela_ordem")
        if total is None and len(first_two) >= 2:
            total = first_two[1]
            alerts.append("preco_total_inferido_pela_ordem")
        if total is None and first_two:
            total = first_two[0]
            alerts.append("familia_com_apenas_um_preco")
    else:
        total = monthly or total or (first_two[0] if first_two else None)

    numeric_values = [Decimal(x["valor_numerico"]) for x in first_two]
    selected = max(numeric_values) if numeric_values else parse_money_br(original_card)
    if not candidates and selected is None:
        alerts.append("preco_nao_identificado")

    validation = "nao_aplicavel"
    difference = ""
    if product_key == "familia" and by_person and total and dependents:
        people = Decimal(int(dependents) + 1)
        calculated = Decimal(by_person["valor_numerico"]) * people
        published = Decimal(total["valor_numerico"])
        delta = abs(calculated - published)
        difference = money_numeric(delta)
        validation = "consistente" if delta <= Decimal("0.05") else "revisar"
        if validation == "revisar":
            alerts.append("preco_total_diverge_de_preco_pessoa_x_pessoas")

    original_numeric = parse_money_br(original_card)
    if original_numeric is not None and selected is not None and original_numeric != selected:
        alerts.append("preco_card_original_diverge_do_preco_selecionado")

    confidence = "alta" if candidates and all(x["confianca"] == "alta" for x in first_two) else "media"
    if not candidates:
        confidence = "baixa"

    def item(index, field):
        return first_two[index].get(field, "") if len(first_two) > index else ""

    return {
        "preco_card_original": original_card,
        "preco_card": money_br(selected),
        "preco_principal": principal,
        "preco_numerico": money_numeric(selected),
        "quantidade_precos_detectados": len(candidates),
        "preco_1": item(0, "valor_formatado"),
        "tipo_preco_1": item(0, "tipo"),
        "contexto_preco_1": item(0, "contexto"),
        "preco_2": item(1, "valor_formatado"),
        "tipo_preco_2": item(1, "tipo"),
        "contexto_preco_2": item(1, "contexto"),
        "preco_por_pessoa": by_person["valor_formatado"] if by_person else "",
        "preco_por_pessoa_numerico": by_person["valor_numerico"] if by_person else "",
        "preco_total": total["valor_formatado"] if total else "",
        "preco_total_numerico": total["valor_numerico"] if total else "",
        "fonte_preco": price_field,
        "confianca_preco": confidence,
        "validacao_preco_familia": validation,
        "diferenca_calculo_familia": difference,
        "precos_detectados": candidates,
        "precos_detectados_json": json.dumps(candidates, ensure_ascii=False, separators=(",", ":")),
        "alertas_preco": alerts,
    }

INFER_FIELDS_OFF=["field_layout_canvas_segundo","field_layout_canvas_adicional","field_preco_principal_7_1_3","field_preco_adicional_original"]
INFER_FIELDS_ON=["field_segundo_layout_canvas_add","field_primeiro_layout_canvas_add","field_preco_adicional_original"]
def infer(o, fields=None):
    t=text(" ".join(raw_fields(o,fields or INFER_FIELDS_OFF))).lower()
    pay="Cartao de credito" if ("cartão" in t or "cartao" in t) else ("Fatura" if "fatura" in t else "")
    stay="12 meses" if ("permanência de 12 meses" in t or "permanencia de 12 meses" in t) else ("Sem permanencia minima" if ("sem permanência" in t or "sem permanencia" in t) else "")
    dep=""
    people=""
    m=re.search(r"(?:você|voce)\s*\+\s*(\d+)\s+dependente",t,re.I) or re.search(r"(\d+)\s+dependente",t,re.I)
    if m:
        dep=m.group(1)
        people=str(int(dep)+1)
    return pay,stay,dep,people

def toggle_available(o):
    """Toggle so e renderizado quando o flag do CMS field_precos_adicionais == "1".
    O rotulo e os campos *_adicional/*_add podem existir como residuo de cadastro
    mesmo em cards SEM toggle (ex.: Familia Plus e Familia VIP), entao o flag e
    obrigatorio; rotulo + variante ON continuam exigidos como sanity check."""
    if one(o,TOGGLE_FLAG_FIELD) != "1": return False
    return bool(one(o,TOGGLE_LABEL_FIELD)) and bool(one(o,"field_oferta_adicional") or one(o,"field_preco_adicional_original"))
def button_url_sku(o, fields):
    raw=unescape(" ".join(raw_fields(o,fields)))
    url=""
    for u in re.findall(r'https?://[^"\'\s<>]+',raw):
        if "lojavirtualtim.com.br" in u or "lojaonline.tim.com.br" in u: url=u.replace("&amp;","&"); break
    m=re.search(r'sku-value="([^"]+)"',raw); sku=m.group(1).strip() if m else ""
    if not sku and url:
        m=re.search(r"/(PRM[0-9A-Z]+)/",url,re.I); sku=m.group(1).upper() if m else ""
    return url,sku
def jornada(url):
    return ";".join(parse_qs(urlparse(url or "").query).get("jornada",[]))
def modal_text(o, field):
    return text(" ".join(raw_fields(o,[field])))
def modal_composition(t):
    m=re.search(r"Pacote de Internet\s*[0-9]+\s*GB\s*:\s*(.+?)(?:\s+does not have a token|\s+Velocidade reduzida|$)",t or "",re.I)
    return m.group(1).strip() if m else ""
def price_without_stay(t):
    m=re.search(r"R\$\s*([0-9.]+,[0-9]{2})/m[eê]s na fatura sem perman",t or "",re.I)
    return m.group(1).replace(".","").replace(",",".") if m else ""
def gb_number(t):
    m=re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*GB",t or "",re.I)
    return Decimal(m.group(1).replace(",",".")) if m else None
def fmt_delta(a,b):
    if a is None or b is None: return ""
    d=b-a
    return str(int(d)) if d==int(d) else f"{d:.2f}"
def dec(v):
    try: return Decimal(v) if v not in ("",None) else None
    except InvalidOperation: return None
def hash_row(r):
    base="|".join(str(r.get(k,"")) for k in ["produto","nid","sku","ddd","preco_numerico","toggle_portabilidade"])
    return hashlib.sha256(base.encode()).hexdigest()[:16]

def parse(page, date):
    soup=BeautifulSoup(page.html,"html.parser"); st=settings(soup); offers=st.get("ofertas") or []; by_ddd=region_index(st.get("regions") or {})
    html_ddds=[x.strip() for x in ((soup.html.get("ddd") if soup.html else "") or "").split(",") if x.strip()]
    conf=PRODUTOS[page.product_key]; rows=[]; details=[]
    for o in offers:
        nid=one(o,"nid"); url=contract_url(o); sku=one(o,"field_sku")
        if not sku:
            m=re.search(r"/(PRM[0-9A-Z]+)/",url,re.I); sku=m.group(1).upper() if m else ""
        pay,stay,deps,people=infer(o); prices=price_data(o,page.product_key,deps)
        nome=one(o,"field_nome_da_oferta") or one(o,"field_subtitle")
        if not nome:
            art=soup.select_one(f'article[about$="/node/{nid}"] .field-subtitle')
            nome=text(art) if art else ""
        locs=[x for x in (parse_location(v,by_ddd) for v in vals(o,"field_oferta_ddd")) if x]
        if not locs: locs=[by_ddd[d] for d in html_ddds if d in by_ddd]
        base={
          "data_extracao":date,"operadora":OPERADORA,"segmento":SEGMENTO,"subsegmento":conf["subsegmento"],"produto":conf["produto"],
          "nid":nid,"sku":sku,"nome_oferta":nome,"titulo_card":one(o,"title"),"franquia":one(o,"field_titulo"),
          "composicao_franquia":one(o,"field_information_text"),**{k:v for k,v in prices.items() if k not in {"alertas_preco"}},
          "preco_adicional":one(o,"field_preco_adicional_original"),"forma_pagamento":pay,"permanencia":stay,"dependentes":deps,"quantidade_pessoas":people,
          "tipo_plano_id":";".join(ids(o,"field_tipo_de_plano")),"filtro_oferta":";".join(vals(o,"field_filtro")),"peso":one(o,"field_peso"),
          "recomendado":one(o,"field_recomendado"),"melhor_oferta":one(o,"field_melhor_oferta"),
          "beneficios":";".join(names(o,"field_beneficios")+names(o,"field_beneficios_destaque")),"outros_beneficios":";".join(names(o,"field_outros_beneficios")),
          "uso_ilimitado_ids":";".join(ids(o,"field_uso_ilimitado")),"contratacao_ids":";".join(ids(o,"field_voce_pode_contratar")),
          "tags_ids":";".join(ids(o,"field_tag")),"regioes_publicadas":";".join(ids(o,"field_regioes")),"ddds_publicados":";".join(x["ddd"] for x in locs),
          "url_contratacao":url,"url_origem":page.final_url,"node_path":f"/{one(o,'langcode')}/node/{nid}" if nid else "",
          "alertas_qualidade":";".join(dict.fromkeys(prices.get("alertas_preco",[])))
        }
        # ---------- v2: variantes do toggle de portabilidade ----------
        has_toggle=toggle_available(o)
        base.update({"toggle_portabilidade":"off","toggle_label":one(o,TOGGLE_LABEL_FIELD),"toggle_disponivel":"1" if has_toggle else "0",
                     "preco_sem_permanencia":price_without_stay(modal_text(o,"field_layout_canvas_segundo")),"jornada":jornada(url)})
        variants={"off":base}
        if has_toggle:
            url_on,sku_on=button_url_sku(o,["field_primeiro_layout_canvas_add","field_segundo_layout_canvas_add"])
            pay_on,stay_on,_,_=infer(o,INFER_FIELDS_ON)
            # field_preco_card_oferta pertence so ao OFF; no ON fica vazio
            prices_on=price_data(o,page.product_key,deps,price_field="field_preco_adicional_original",card_field=None)
            mt_on=modal_text(o,"field_segundo_layout_canvas_add")
            on={**base,**{k:v for k,v in prices_on.items() if k not in {"alertas_preco"}}}
            on.update({"sku":sku_on,"url_contratacao":url_on,"jornada":jornada(url_on),
                       "franquia":one(o,"field_oferta_adicional") or base["franquia"],
                       "composicao_franquia":modal_composition(mt_on),
                       "preco_adicional":"","forma_pagamento":pay_on or pay,"permanencia":stay_on or stay,
                       "preco_sem_permanencia":price_without_stay(mt_on),
                       # field_melhor_oferta_add vem vazio, mas o site mantem o selo com o toggle ligado (validado em print)
                       "melhor_oferta":one(o,"field_melhor_oferta_add") or base["melhor_oferta"],
                       "toggle_portabilidade":"on",
                       "alertas_qualidade":";".join(dict.fromkeys(prices_on.get("alertas_preco",[])))})
            dg=fmt_delta(gb_number(base["franquia"]),gb_number(on["franquia"]))
            dp=fmt_delta(dec(base["preco_numerico"]),dec(on["preco_numerico"]))
            base.update({"sku_par":on["sku"],"franquia_par":on["franquia"],"preco_numerico_par":on["preco_numerico"],"delta_franquia_gb":dg,"delta_preco":dp})
            on.update({"sku_par":base["sku"],"franquia_par":base["franquia"],"preco_numerico_par":base["preco_numerico"],"delta_franquia_gb":dg,"delta_preco":dp})
            variants["on"]=on
        details.append({"campos_tratados":variants,"ddds":locs,"raw":o})
        for v in variants.values():
            for loc in locs:
                r={**v,**loc}; r["hash_oferta"]=hash_row(r); rows.append(r)
    meta={"produto":conf["produto"],"rota_solicitada":page.route,"uf_html":(soup.html.get("state","") if soup.html else "").upper(),"ddds_html":html_ddds,
          "url_solicitada":page.requested_url,"url_final":page.final_url,"status_http":page.status,"fonte":page.source,
          "quantidade_ofertas":len(offers),"quantidade_ofertas_com_toggle":sum(1 for d in details if "on" in d["campos_tratados"]),"quantidade_linhas_expandidas":len(rows),"ofertas":details}
    return rows,meta

def session():
    s=requests.Session(); retry=Retry(total=3,backoff_factor=1,status_forcelist=(429,500,502,503,504),allowed_methods=("GET",),respect_retry_after_header=True)
    s.mount("https://",HTTPAdapter(max_retries=retry,pool_connections=10,pool_maxsize=10))
    s.headers.update({"Accept":"text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8","Accept-Language":"pt-BR,pt;q=0.9","User-Agent":"Mozilla/5.0 (compatible; TIMPosPagoResearch/1.0)"})
    return s

def fetch(s, product, route, timeout):
    url=f"{BASE_URL}/{route}/{PRODUTOS[product]['path']}"; r=s.get(url,timeout=timeout,allow_redirects=True)
    if r.status_code!=200: raise RuntimeError(f"HTTP {r.status_code} para {url}")
    if "html" not in (r.headers.get("Content-Type") or "").lower(): raise RuntimeError(f"Content-Type inesperado: {r.headers.get('Content-Type')}")
    return Page(product,route,url,r.url,r.status_code,r.text,"rede")

def dedupe(rows: Iterable[dict]):
    out={}
    for r in rows:
        key=(r["produto"],r["nid"],r["sku"],r["ddd"],r["preco_principal"],r.get("toggle_portabilidade",""))
        current=out.get(key)
        if current is None or f"/{r['rota_regional']}/" in r["url_origem"]: out[key]=r
    return sorted(out.values(),key=lambda r:(r["produto"],r["uf"],int(r["ddd"] or 0),r["nome_oferta"],r["nid"],r.get("toggle_portabilidade","")))

def write(outdir, rows, pages, date):
    outdir.mkdir(parents=True,exist_ok=True)
    # <DATA> do nome dos arquivos = dia da execução (parte AAAA-MM-DD do
    # timestamp 'date', capturado no início da execução em now_iso()).
    date_tag=date[:10]
    jp=outdir/f"tim_pos_pago_{date_tag}.json"; cp=outdir/f"tim_pos_pago_{date_tag}.csv"
    payload={"metadata":{"data_extracao":date,"operadora":OPERADORA,"segmento":SEGMENTO,"produtos":[PRODUTOS[k]["produto"] for k in PRODUTOS],"quantidade_paginas":len(pages),"quantidade_registros_csv":len(rows),"criterio_linha_csv":"uma linha por produto x oferta x DDD x toggle_portabilidade (off/on)","versao_scraper":"v2","fonte_principal":"drupalSettings.ofertas","regra_preco":"classificacao semantica dos elementos HTML do campo principal; preco_card usa o maior dos dois primeiros precos"},"paginas":pages,"registros_tratados":rows}
    # U+2028/U+2029 (Line/Paragraph Separator) vem do HTML da TIM (ex.: "bônus exclusivo\u2028para redes sociais").
    # JSON aceita esses caracteres crus, mas VS Code/JS os tratam como quebra de linha ("Unusual Line Terminators").
    # Escapar como \\u2028/\\u2029 mantem o JSON valido e identico ao ser lido (json.load devolve o mesmo texto).
    json_text=json.dumps(payload,ensure_ascii=False,indent=2).replace("\u2028","\\u2028").replace("\u2029","\\u2029")
    jp.write_text(json_text,encoding="utf-8")
    with cp.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=CSV_COLS,delimiter=";",extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    return jp,cp

def args():
    p=argparse.ArgumentParser(description="Scraper TIM Black e TIM Black Familia por UF e DDD")
    p.add_argument("--output-dir",default="output"); p.add_argument("--products",nargs="*",choices=PRODUTOS,default=list(PRODUTOS)); p.add_argument("--routes",nargs="*",default=ROTAS)
    p.add_argument("--input-regular"); p.add_argument("--input-familia"); p.add_argument("--timeout",type=int,default=40); p.add_argument("--delay-min",type=float,default=1); p.add_argument("--delay-max",type=float,default=2.5); p.add_argument("--fail-fast",action="store_true")
    return p.parse_args()

def main():
    a=args(); logging.basicConfig(level=logging.INFO,format="%(asctime)s | %(levelname)s | %(message)s"); date=now_iso(); rows=[]; pages=[]; errors=[]
    local={"regular":a.input_regular,"familia":a.input_familia}
    if any(local.values()):
        for product,path in local.items():
            if not path: continue
            html=Path(path).read_text(encoding="utf-8",errors="replace"); soup=BeautifulSoup(html,"html.parser"); route=(soup.html.get("state") if soup.html else "local") or "local"
            rr,mm=parse(Page(product,route,str(Path(path).resolve()),str(Path(path).resolve()),200,html,"arquivo_local"),date); rows+=rr; pages.append(mm)
    else:
        s=session(); jobs=[(p,r) for p in a.products for r in a.routes]
        for i,(p,r) in enumerate(jobs,1):
            logging.info("[%d/%d] %s | %s",i,len(jobs),p,r)
            try:
                rr,mm=parse(fetch(s,p,r,a.timeout),date); rows+=rr; pages.append(mm); logging.info("%s/%s: %d ofertas (%d com toggle), %d linhas",p,r,mm["quantidade_ofertas"],mm["quantidade_ofertas_com_toggle"],len(rr))
            except Exception as e:
                logging.error("Falha %s/%s: %s",p,r,e); errors.append({"produto":p,"rota":r,"erro":str(e)})
                if a.fail_fast: raise
            if i<len(jobs): time.sleep(random.uniform(a.delay_min,a.delay_max))
    rows=dedupe(rows)
    if errors: pages.append({"erros":errors})
    if not rows: logging.error("Nenhuma oferta extraida"); return 2
    jp,cp=write(Path(a.output_dir),rows,pages,date); logging.info("Concluido: %d registros",len(rows)); logging.info("JSON: %s",jp); logging.info("CSV: %s",cp); return 0
if __name__=="__main__": sys.exit(main())

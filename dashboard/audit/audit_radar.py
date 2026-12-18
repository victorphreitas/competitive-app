#!/usr/bin/env python3
"""
audit_radar.py — Auditoria pós-atualização do Radar Competitivo (v17).

v17 (14/10/2026): integridade das ofertas, KPIs da Dispersão (RG/AX),
linhas adicionais (campo opcional dep + recálculo do tooltip via depRows()),
textos removidos que não podem voltar, render da Dispersão e passos de render
isolados (um erro não derruba os demais). Todas as checagens da v14 mantidas.

Uso:
  python dashboard/audit/audit_radar.py dashboard/NOVO.html --old-date 28/09 [--base dashboard/ANTERIOR.html] [--no-render]

Bloqueante (exit 1) se qualquer checagem [FAIL] ocorrer.
[WARN] = revisão humana obrigatória antes de enviar a executivos.
Não altera o HTML. Só lê e reporta.
"""
import argparse, json, os, re, sys, html as H

ap = argparse.ArgumentParser()
ap.add_argument("file")
ap.add_argument("--old-date", required=True, help="data da coleta ANTERIOR, ex.: 28/09")
ap.add_argument("--base", help="HTML da versão anterior, para diff de layout")
ap.add_argument("--chromium", help="executável Chromium")
ap.add_argument("--no-render", action="store_true", help="pula a seção 8 (sem navegador)")
a = ap.parse_args()

chromium_path = a.chromium or os.environ.get("RADAR_CHROMIUM")
if chromium_path is None:
    opt_chromium = "/opt/pw-browsers/chromium-1208/chrome-linux64/chrome"
    if os.path.exists(opt_chromium):
        chromium_path = opt_chromium

src = open(a.file, encoding="utf-8").read()
FAIL, WARN = [], []
def fail(m): FAIL.append(m); print("[FAIL]", m)
def warn(m): WARN.append(m); print("[WARN]", m)
_mark=[0]
def ok(m):
    if len(FAIL)==_mark[0]: print("[ OK ]", m)
    _mark[0]=len(FAIL)

# ---------- 1. Extração do DB (contrato do delimitador) ----------
i = src.find("const DB = "); j = src.find(";\nconst ALL=")
if i < 0 or j < 0: fail("Delimitador 'const DB = ' ... ';\\nconst ALL=' quebrado"); sys.exit(1)
DB = json.loads(src[i+len("const DB = "):j]); ok("DB extraído e JSON válido")
SEGS = ["controle", "express", "pos", "pre"]
coleta = DB["meta"]["coleta"]; cdd = "/".join(coleta.split("-")[::-1][:2])

# ---------- 2. Invariantes de dado ----------
req = ["op","plano","gb","preco","etiqueta","comp","cobranded","toggle","offer","cluster","cpg","seg"]
for s in SEGS:
    for o in DB[s]:
        miss = [k for k in req if k not in o]
        if miss: fail(f"{s}: {o.get('plano')} sem campos {miss}")
        if o.get("seg") != s: fail(f"{o['plano']}: seg='{o.get('seg')}' dentro de DB.{s}")
        if o["gb"] and abs(round(o["preco"]/o["gb"], 2) - o["cpg"]) > 0.011:
            fail(f"cpg errado: {o['plano']} {o['preco']}/{o['gb']} = {o['preco']/o['gb']:.2f} ≠ {o['cpg']}")
ok("Campos obrigatórios, seg e cpg conferidos")

# ---------- 2b. Integridade das ofertas (v17) ----------
seen_offer, seen_key = {}, {}
for s in SEGS:
    for o in DB[s]:
        nm_ = o.get("plano")
        if o.get("op") not in ("tim", "vivo", "claro"): fail(f"{s}: {nm_} com op inválido ({o.get('op')})")
        if not isinstance(o.get("preco"), (int, float)) or o["preco"] <= 0: fail(f"{s}: {nm_} com preço inválido ({o.get('preco')})")
        if not isinstance(o.get("gb"), int) or o["gb"] <= 0: fail(f"{s}: {nm_} com GB inválido ({o.get('gb')}): precisa ser inteiro > 0")
        if not str(o.get("offer", "")).strip(): fail(f"{s}: {nm_} sem código de oferta")
        ko = (o.get("op"), s, str(o.get("offer")))
        if ko in seen_offer: fail(f"{s}: código {o.get('offer')} duplicado ({seen_offer[ko]} e {nm_})")
        seen_offer[ko] = nm_
        kk = f"{o.get('op')}|{s}|{nm_}|{o.get('gb')}"
        if kk in seen_key: fail(f"Chave duplicada no catálogo: {kk} (uma das ofertas some do hist)")
        seen_key[kk] = 1
        if o.get("op") == "claro" and re.search(r"Fam[ií]lia \(\d+ linhas\)", nm_ or ""):
            fail(f"{nm_}: Claro Família voltou como plano. Desde a v24 é variação no tooltip (dep), não oferta")
ok("Integridade das ofertas: op, preço, GB, código e chave únicos")

# ---------- 2c. Linhas adicionais / dependentes (dep, v17) ----------
def dep_norm(d):
    """Espelho Python de depNorm() do HTML. None = tooltip sem o bloco."""
    if not d: return None
    if "max" in d and "pagas" not in d:
        d = {"gratis": 0, "pagas": d.get("max"), "tipos": [{"nome": "Dependente", "preco": d.get("add")}]}
    def num(v):
        try: return float(v)
        except (TypeError, ValueError): return None
    def iint(v):
        f = num(0 if v is None else v)
        return int(f) if f is not None and f == int(f) and f >= 0 else None
    g, p = iint(d.get("gratis")), iint(d.get("pagas"))
    if g is None or p is None or g + p == 0: return None
    tipos = [{"nome": t["nome"], "preco": num(t.get("preco"))} for t in (d.get("tipos") or [])
             if isinstance(t, dict) and t.get("nome") and (num(t.get("preco")) or 0) > 0]
    if p > 0 and not tipos: return None
    return {"gratis": g, "pagas": p, "tipos": tipos}
def dep_expected(o):
    """Valores em R$ que o tooltip precisa mostrar, na ordem em que aparecem."""
    d = dep_norm(o.get("dep"))
    if not d: return None
    seq = [t["preco"] for t in d["tipos"]]
    seq += [o["preco"]] * d["gratis"]
    if d["pagas"]:
        lo, hi = min(t["preco"] for t in d["tipos"]), max(t["preco"] for t in d["tipos"])
        for k in range(1, d["pagas"] + 1):
            a_, b_ = round(o["preco"] + k * lo, 2), round(o["preco"] + k * hi, 2)
            seq += [a_] if a_ == b_ else [a_, b_]
    return seq
DEP = []
for s in SEGS:
    for o in DB[s]:
        if "dep" not in o: continue
        d = o["dep"]; nm_ = o["plano"]
        if not isinstance(d, dict): fail(f"{nm_}: dep não é objeto"); continue
        if "max" in d and "pagas" not in d: warn(f"{nm_}: dep no formato antigo {{max,add}}: migrar para {{gratis,pagas,tipos}} (§4.7)")
        if dep_norm(d) is None:
            fail(f"{nm_}: dep presente mas inválido {d}: o tooltip esconderia a regra sem aviso"); continue
        if not d.get("fonte"): warn(f"{nm_}: dep sem 'fonte'")
        elif "CONFIRMAR" in str(d["fonte"]).upper(): warn(f"{nm_}: dep marcado como A CONFIRMAR: declarar no relatório")
        DEP.append(o)
if DEP and "function depRows(" not in src: fail("Há ofertas com dep, mas a função depRows() não existe no HTML")
ok(f"Linhas adicionais: {len(DEP)} oferta(s) com dep válido")

# ---------- 3. Faixas de preço: colisão silenciosa ----------
arr = lambda n: [float(x) for x in re.search(r"(?:const |,)"+n+r"=\[([^\]]*)\]", src).group(1).split(",")]
PR = {"controle": arr("PC"), "express": arr("PE"), "pos": arr("PP"), "pre": arr("PR")}
near = lambda a, v: min(a, key=lambda y: (abs(y-v), a.index(y)))
for s in SEGS:
    cells = {}
    for o in DB[s]:
        cells.setdefault((o["op"], near(PR[s], o["preco"])), set()).add(o["preco"])
    for (op, f), ps in cells.items():
        if len(ps) > 1 and max(ps) - min(ps) > 0.02:
            fail(f"{s}/{op}: preços {sorted(ps)} colidem na faixa R$ {f:g} (oferta some da matriz)")
    used = {f for (_, f) in cells}
    for f in PR[s]:
        if f not in used: warn(f"{s}: faixa R$ {f:g} sem nenhuma oferta (coluna vazia)")
ok("Faixas PC/PE/PP/PR verificadas")

# ---------- 3b. KPIs da Dispersão: RG (sliders) e AX (eixos) (v17) ----------
def seg_map(name):
    mm = re.search(r"\b" + name + r"=\{([^}]*)\}", src)
    if not mm: return None
    return {k: [float(x) for x in v.split(",")] for k, v in re.findall(r"(\w+):\[([\d.,\s]+)\]", mm.group(1))}
RGm, AXm = seg_map("RG"), seg_map("AX")
if not RGm or not AXm:
    fail("RG (dispSetRanges) ou AX (scatter) não encontrados no JS")
else:
    for s in SEGS:
        if s not in RGm or s not in AXm: fail(f"Dispersão: RG/AX sem o segmento '{s}'"); continue
        pmin, pmax, gmin, gmax = RGm[s]; ax, ay = AXm[s]
        if ax < pmax or ay < gmax: warn(f"Dispersão {s}: AX {AXm[s]} abaixo do teto do RG {RGm[s]}")
        for o in DB[s]:
            if not (pmin <= o["preco"] <= pmax): fail(f"Dispersão {s}: {o['plano']} R$ {o['preco']} fora do RG de preço [{pmin:g}, {pmax:g}]: some com ◀ mín")
            if not (gmin <= o["gb"] <= gmax): fail(f"Dispersão {s}: {o['plano']} {o['gb']}GB fora do RG de GB [{gmin:g}, {gmax:g}]")
            if o["preco"] > ax or o["gb"] > ay: fail(f"Dispersão {s}: {o['plano']} fora do eixo AX {AXm[s]}")
ok("Dispersão: todas as ofertas dentro de RG e AX do segmento")

# ---------- 4. Histórico ----------
ids = sorted(DB["hist"]); last = DB["hist"][ids[-1]]
if ids[-1] != coleta: fail(f"Última chave de DB.hist ({ids[-1]}) ≠ meta.coleta ({coleta})")
for s in SEGS:
    for o in DB[s]:
        k = f"{o['op']}|{s}|{o['plano']}|{o['gb']}"
        if k not in last: fail(f"Snapshot {ids[-1]} sem a chave {k}")
        elif abs(last[k]-o["preco"]) > 0.001: fail(f"Snapshot ≠ catálogo: {k} hist={last[k]} db={o['preco']}")
cat = {f"{o['op']}|{s}|{o['plano']}|{o['gb']}" for s in SEGS for o in DB[s]}
for k in last:
    if k not in cat: fail(f"Chave órfã no snapshot {ids[-1]}: {k}")
ok(f"Snapshot {ids[-1]} 1:1 com o catálogo ({len(last)} chaves) · {len(ids)} coletas no histórico")

# ---------- 5. Meta e textos fixos ----------
n = sum(len(DB[s]) for s in SEGS)
if DB["meta"]["ofertas"] != n: fail(f"meta.ofertas={DB['meta']['ofertas']} mas catálogo tem {n}")
m = re.search(r'side-foot">Coleta <b>([^<]+)</b><br>27 UFs · (\d+) ofertas', src)
if not m or m.group(1) != "/".join(coleta.split("-")[::-1]) or int(m.group(2)) != n:
    fail(f"Rodapé lateral desatualizado: {m.groups() if m else 'não encontrado'} (esperado {coleta} · {n})")
for op in ["tim","vivo","claro"]:
    if DB["meta"].get(op+"_coleta") != coleta: warn(f"meta.{op}_coleta={DB['meta'].get(op+'_coleta')} ≠ {coleta}")
if DB["meta"].get("pre_coleta") != coleta: warn(f"meta.pre_coleta={DB['meta'].get('pre_coleta')} ≠ {coleta}")
for op in ["tim","vivo","claro"]:
    r = DB["regional"][op]
    for s in SEGS:
        if s not in r.get("seg_card", {}) or s not in r.get("bullets_seg", {}):
            fail(f"regional.{op}: falta seg_card/bullets_seg de '{s}'")

# Data antiga sobrando (fora do DB.hist, onde é legítima)
body = src[:i] + src[j:]
dbtxt = json.dumps({k: v for k, v in DB.items() if k != "hist"}, ensure_ascii=False)
od = a.old_date
for txt, where in [(body, "HTML/JS"), (dbtxt, "DB (regional/clusters)")]:
    for mm in re.finditer(re.escape(od), txt):
        ctx = H.unescape(re.sub("<[^>]+>", "", txt[max(0, mm.start()-70):mm.end()+40])).replace("\n", " ")
        warn(f"'{od}' ainda em {where}: …{ctx}…  → é comparação legítima (de→para) ou texto vencido?")
if f"{cdd}" not in body: fail(f"A data nova {cdd} não aparece em nenhum texto do HTML")

# ---------- 6. Leitura executiva do cluster (frases fixas no template) ----------
C = DB["clusters_pre_tim"]["clusters"]
top = max(C, key=lambda c: c["base"]); acq = [c for c in C if c["id"] != top["id"]]; std = acq[0]
mk = lambda op, p: max([x for x in DB["pre"] if x["op"] == op and x["preco"] == p], key=lambda x: x["gb"], default=None)
if any(c["preco"] == top["preco"] for c in acq): fail("Leitura cluster: 'único cluster em que a oferta custa X' ficou FALSA")
if len({(c["gb"], c["preco"]) for c in acq}) > 1: fail("Leitura cluster: clusters de aquisição com ofertas diferentes; texto assume uma só")
for op in ["vivo", "claro"]:
    o = mk(op, std["preco"])
    if o and o["gb"] >= std["gb"]: fail(f"Leitura cluster: 'acima da {op}' FALSO ({op} {o['gb']}GB ≥ {std['gb']}GB)")
tx = mk("tim", std["preco"])
if tx and not (1.7 <= std["gb"]/tx["gb"] < 2.0): fail(f"Leitura cluster: 'quase o dobro' FALSO ({std['gb']}/{tx['gb']}={std['gb']/tx['gb']:.2f})")
lg = max([c for c in C if c["beneficio_meses"]], key=lambda c: c["beneficio_meses"])
if lg["publico"] != "Todos os clientes gross": fail("Leitura cluster: 'público aberto a todos os clientes gross' FALSO")
alld = [d for c in C for d in c["ddds"]]
if len(alld) != 67 or len(set(alld)) != 67: fail(f"Nota 'Os 67 DDDs… classificados' FALSA ({len(set(alld))} únicos)")
fz = next((c for c in C if 85 in c["ddds"]), None)
if not fz or fz["id"] != "desafio": fail("Nota 'Fortaleza (DDD 85) está em Desafio' FALSA")
sb, sr = sum(c["base"] for c in C), sum(c["recarga"] for c in C)
# v17: a nota "somam X% e Y%" foi REMOVIDA na v16 (decisão do Pré-Pago). A v14
# exigia o texto e gerava FAIL falso; agora a checagem falha se ele VOLTAR.
if re.search(r"somam \d+% e \d+%", src): fail("Nota 'somam X% e Y%' voltou — removida na v16, não recriar (§5.2)")
_nocom = re.sub(r"/\*[\s\S]*?\*/", "", src[:i] + src[j:])
for t_ in ["Como ler", "Leitura executiva"]:
    if t_ in _nocom: warn(f"Texto '{t_}' encontrado fora de comentário — removido na v16 (§5.2). Confirme que não voltou à tela")
ok("Leitura executiva e notas da visão de clusters checadas contra o DB")

# ---------- 7. CO_DATA ----------
months = re.search(r"const CO_MONTHS=\[([^\]]*)\]", src).group(1)
nm = len(months.split(","))
mes = ["Janeiro","Fevereiro","Março","Abril","Maio","Junho","Julho","Agosto","Setembro","Outubro","Novembro","Dezembro"][int(coleta[5:7])-1]
if f"'{mes}'" not in months: fail(f"CO_MONTHS={months} não contém '{mes}' (mês da coleta) — decisão de layout: perguntar ao usuário")
co = src[src.find("const CO_DATA="):src.find("let coSeg=")]
for s in SEGS:
    blk = co[co.find(s+":{"):]
    for op in ["tim","vivo","claro"]:
        sub = blk[blk.find(op+":["):]; sub = sub[:sub.find("],")]
        cells = sub.count("{dir:") + sub.count("{flat:")
        if cells != nm: fail(f"CO_DATA.{s}.{op}: {cells} célula(s) para {nm} mês(es)")
ok("CO_DATA: 4 segmentos × 3 operadoras × meses conferidos")

# ---------- 8. Render: todas as combinações de filtro ----------
import contextlib
_render = not a.no_render
if a.no_render: warn("--no-render: seção 8 pulada (render, tooltip de dep e Dispersão não testados)")
else:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        _render = False; warn("playwright indisponível — render não testado")
def step(name, fn):
    """v17: cada passo é isolado. Seletor ausente ou erro vira FAIL daquele passo, sem derrubar os outros."""
    _mark[0] = len(FAIL)  # o OK de um passo não depende de FAIL de passos anteriores
    try: fn()
    except Exception as e: fail(f"Render/{name}: {str(e).splitlines()[0][:160]}")
_RS = re.compile(r"R\$\s?(\d{1,3}(?:\.\d{3})*(?:,\d+)?|\d+(?:,\d+)?)")
def brl(t): return float(t.replace(".", "").replace(",", "."))
if _render:
  with sync_playwright() as p:
    kw = {"executable_path": chromium_path} if chromium_path else {}
    b = p.chromium.launch(**kw); pg = b.new_page(viewport={"width": 1500, "height": 1000}); pg.set_default_timeout(5000)
    errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.route("**/fonts.googleapis.com/**", lambda r: r.abort())
    pg.goto("file://" + os.path.abspath(a.file))
    def _resumo():
        for s in SEGS:
            pg.click(f'#f-co [data-coseg="{s}"]')
            if pg.evaluate("document.querySelectorAll('#co-grid .co-cell').length") != 3*nm: fail(f"Resumo/{s}: células ≠ {3*nm}")
    step("Resumo", _resumo)
    def _geo():
        pg.click('#nav [data-p="geo"]')
        for op in ["tim","vivo","claro"]:
            for s in SEGS:
                pg.click(f'#f-geo [data-geo="{op}"]'); pg.click(f'#f-geo [data-gseg="{s}"]')
                cl = pg.evaluate("getComputedStyle(document.getElementById('geocl-body')).display") != "none"
                if (op == "tim" and s == "pre") != cl: fail(f"Geografia {op}+{s}: visão errada (cluster={cl})")
                if cl and pg.evaluate("document.querySelectorAll('#geocl-body .clx').length") != len(C): fail("Clusters não renderizaram")
                if not cl and not pg.evaluate("document.getElementById('geo-card').innerText.trim().length"): fail(f"Geografia {op}+{s}: card vazio")
    step("Geografia", _geo)
    def _price():
        pg.click('#nav [data-p="price"]')
        if "undefined" in pg.inner_text("#matrix-holder") or "NaN" in pg.inner_text("#matrix-holder"): fail("Price Point com undefined/NaN")
    step("Price Point", _price)
    def _dep():
        # v17: recálculo independente. Python calcula o esperado a partir do dep;
        # o navegador roda o depRows() real; os valores em R$ precisam bater na ordem.
        if not pg.evaluate("typeof depRows==='function'"):
            if DEP: fail("depRows() não está acessível na página")
            return
        out = pg.evaluate("""()=>{const r={};['controle','express','pos','pre'].forEach(s=>DB[s].forEach(o=>{
            r[o.op+'|'+s+'|'+o.offer]=depRows(o).replace(/<\\/i>/g,'\\n').replace(/<[^>]+>/g,'');}));return r;}""")
        n_ok = 0
        for s in SEGS:
            for o in DB[s]:
                got = out.get(f"{o['op']}|{s}|{o['offer']}", "")
                exp = dep_expected(o)
                if exp is None:
                    if got.strip(): fail(f"Tooltip {o['plano']}: mostra linhas adicionais sem dep válido")
                    continue
                vals = [brl(x) for x in _RS.findall(got)]
                if "NaN" in got or "undefined" in got: fail(f"Tooltip {o['plano']}: NaN/undefined nas linhas adicionais")
                elif [round(v, 2) for v in vals] != [round(v, 2) for v in exp]:
                    fail(f"Tooltip {o['plano']}: valores {vals} ≠ esperado {exp}")
                else: n_ok += 1
        ok(f"Tooltip de linhas adicionais: {n_ok} plano(s) recalculados e iguais ao esperado")
    step("Linhas adicionais", _dep)
    def _disp():
        pg.click('#nav [data-p="disp"]')
        h = pg.inner_text("#scatter-holder") + pg.inner_html("#scatter-holder")
        if "NaN" in h or "undefined" in h: fail("Dispersão com NaN/undefined")
        c = pg.inner_text("#cnt-disp")
        mm = re.search(r"(\d+) ofertas", c)
        if not mm: fail(f"Dispersão: contador ilegível ('{c}')")
        elif not (0 < int(mm.group(1)) <= sum(len(DB[s]) for s in SEGS)): fail(f"Dispersão: contador {mm.group(1)} fora do catálogo")
        else: ok(f"Dispersão: render sem NaN, contador {mm.group(1)} ofertas no filtro padrão (15 combinações com ◀ mín = checagem manual)")
    step("Dispersão", _disp)
    def _tl():
        pg.click('#nav [data-p="timeline"]')
        for s in SEGS:
            pg.click(f'#f-tl [data-seg="{s}"]')
            for d in ["op", "price", "plan"]:
                pg.click(f'#f-tl [data-drill="{d}"]')
                if "NaN" in pg.inner_html("#tl-chart-holder"): fail(f"Linha do Tempo {s}/{d}: NaN no gráfico")
    step("Linha do Tempo", _tl)
    step("Tema", lambda: (pg.click("#themebtn"), pg.click("#themebtn")))
    if errs: fail(f"Erros JS: {errs}")
    else: ok("Render: Resumo 4 seg · Geografia 12 combinações · Price Point · Linhas adicionais · Dispersão · Linha do Tempo 4×3 · tema — sem erro JS")
    b.close()

# ---------- 9. Layout intocado (opcional) ----------
if a.base:
    old = open(a.base, encoding="utf-8").read()
    css = lambda t: t[t.find("<style>"):t.find("</style>")]
    ids_ = lambda t: sorted(set(re.findall(r'id="([^"]+)"', t)))
    if css(old) != css(src): fail("CSS mudou em relação à versão base")
    if ids_(old) != ids_(src): fail(f"IDs do DOM mudaram: {set(ids_(old)) ^ set(ids_(src))}")
    fn = lambda t: sorted(set(re.findall(r"function (\w+)\(", t)))
    if fn(old) != fn(src): fail(f"Funções JS mudaram: {set(fn(old)) ^ set(fn(src))}")
    if not FAIL: ok("CSS, IDs do DOM e funções JS idênticos à versão base")

print(f"\nRESULTADO: {len(FAIL)} FAIL · {len(WARN)} WARN")
sys.exit(1 if FAIL else 0)

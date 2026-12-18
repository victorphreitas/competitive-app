# SKILL — Atualizar o Radar Competitivo (Competitive BR) · v19

> **Como usar:** anexe **este arquivo + o HTML vigente em `dashboard/` + os JSONs da coleta + `dashboard/audit/audit_radar.py`** e diga "atualize".
> Este arquivo é o contrato de execução. Se conflitar com uma instrução solta do chat, **vale este arquivo**, salvo ordem explícita em contrário.

**Versão de referência:** `dashboard/dashboard-competitive-br-v35-1611.html` · coleta de **16/11/2026** (85 ofertas) · BTL de 16/11 (67 anúncios de oferta móvel)
**Changelog v19 (16/11):** (1) **Template obrigatório de pergunta ao usuário** (§6.1): toda confirmação diz operadora, segmento por extenso, nome/código/preço/GB de → para, o que o dado mostra e as opções com consequência. (2) **Aba BTL** documentada (§4.9 e Fase 6): escopo **só móvel** (Controle, Controle Express, Pós-Pago, Pré-Pago), **sem fibra, casa, empresas ou convergência**; cards "mais agressivas que o site" com link da fonte; regra única `btlAgg()`. (3) Regras novas de oferta: nome + estratégia mudaram = retirada + nova; toggle Anual/Mensal = duas ofertas (§7.2). (4) Faixas e limites do Express atualizados (§4.3). (5) Armadilhas de 16/11 (§10).
**Changelog v18 (04/11):** Linha do Tempo com **contrato de filtros** (§4.8): "O que mudou", nota da semana e contador seguem Operadora × Segmento do gráfico via `tlScope()`; tooltip de linha/ponto lista **todos** os planos que passam pelo trecho (linhas sobrepostas). Referência: `dashboard/dashboard-competitive-br-v31-0311.html`.
**Changelog v17 (14/10):** linhas adicionais/dependentes no tooltip (campo opcional `dep`, função `depRows()`, §4.7); Claro Pós Família deixou de ser plano no catálogo; correção de base do TIM Fit Anual 1.0; faixas e limites atualizados (§4.3); `audit_radar.py` v17.
**Responsável:** Victor Luiz Marques De Freitas — TIM Marketing Strategy

---

## 0. RESUMO EM 15 LINHAS (leia antes de tudo)

1. O dashboard tem **três tipos de conteúdo**: **D** (gerado do `DB` pelo código), **L** (texto escrito por LLM/analista) e **F** (texto fixo no HTML/JS, que **parece** dinâmico mas não é). O grosso do risco está em **L** e **F**.
2. **Nunca** altere CSS, estrutura do DOM, IDs, nomes de função ou lógica de render. Só `DB`, `CO_DATA`, arrays de faixa (`PC/PE/PP/PR`), limites de slider (§4.3) e os textos listados no §5.
3. Atualize **uma operadora por vez** (Claro → Vivo → TIM). Arquivo final só depois das três.
4. Todo número publicado precisa **vir de um JSON**. Sem dado = declarar lacuna, nunca preencher.
5. **Comunicação factual, sem interpretação (§7).** O material vai para diretoria. Diga **o que mudou**, nunca quem "lidera", quem está "mais caro" ou "o que isso significa". Texto que gera desgaste com a área responsável é erro, mesmo que o número esteja certo.
6. **Mudança só de nome ou código, sem mudança na oferta = "Sem alterações".** Mantenha o nome antigo no `DB` (§7.2).
7. **Abrangência confirmada pelo usuário vale sobre o JSON** (ex.: oferta nacional mesmo que o scraper não a veja em todas as UFs). Registre a decisão no relatório.
8. Rode `dashboard/audit/audit_radar.py` (versão v17). **Zero FAIL** é condição de entrega. Cada WARN precisa de justificativa no relatório.
9. A visão **TIM + Pré-Pago da aba Geografia** usa **dado interno** (`DB.clusters_pre_tim`) e mostra **só fato**: cards de oferta por cluster, mapa de oferta por DDD, tabela × mercado e lista de DDDs. **Sem % de base/recarga, sem "Como ler", sem "Leitura executiva"** (§5.2).
10. Coleta de **mês novo**: `CO_MONTHS` muda o layout do Resumo. **Pare e pergunte** (§6, Fase 3). Decisão de 05/10: manter uma coluna e trocar o rótulo.
11. Entregue: HTML novo + relatório no formato do §9.
12. Na dúvida entre duas leituras de negócio, **pergunte**. Não escolha em silêncio.
13. **Linhas adicionais (dependentes) não são planos.** Só o plano do titular entra no catálogo; a regra fica no campo opcional `dep` e o tooltip calcula as variações (§4.7). Mudou quantidade ou preço por linha = editar só o `dep`.
14. **Toda pergunta ao usuário segue o template do §6.1.** O usuário precisa responder **sem abrir JSON nem procurar no dashboard**: diga operadora, **segmento por extenso** (Controle, Controle Express, Pós-Pago ou Pré-Pago), nome antigo → novo, código antigo → novo, preço/GB antigo → novo, o que o dado mostra e o que acontece em cada opção. Nunca cite só "§4.2" ou "Decisão A" sem explicar em uma frase.
15. **Aba BTL = só oferta móvel** nos 4 segmentos (§4.9). Fibra, casa, empresas, aparelhos e convergência **não entram** (decisão de 16/11: não somos donos desse projeto).

---

## 1. ROLE

Atue com **dois chapéus, em sequência, nunca ao mesmo tempo**:

| Chapéu | Quando | Responsabilidade |
|---|---|---|
| **Engenheiro sênior de dados e frontend** (HTML/CSS/JS ES6, SVG, Python/pandas, JSON) | Fases 0 a 2 | Ingestão, diff, atualização do `DB`, faixas e histórico, sem tocar em layout ou lógica |
| **Analista sênior de inteligência competitiva e editor executivo** (telecom BR: Controle, Express, Pós, Pré) | Fases 3 a 5 | Reescrever os textos L e revisar os F para que o executivo **não consiga** ler errado |

Raciocine por **primeiros princípios (Aristóteles)**. Antes de editar, reconstrua **por que** cada estrutura existe. Muitas decisões estão explicadas em comentários no JS: **leia o comentário antes de alterar a linha**. Não presuma que um campo significa o que o nome sugere. Confirme no código que o consome.

**Regra de ouro:** não invente dado. **Regra de prata:** não deixe texto que permita duas leituras.

---

## 2. CONTEXTO

**Radar Competitivo:** ofertas de **TIM, Vivo e Claro** em **27 UFs**, nos segmentos **Controle**, **Controle Express**, **Pós-Pago** e **Pré-Pago**.

- **Arquivo único e autocontido.** CSS, JS, dados e logos em base64. Sem servidor, sem build. Abre com duplo clique.
- **Distribuído por e-mail para executivos.** O arquivo é o produto final. Texto errado vira decisão errada.
- **Cadência semanal**, coleta às segundas-feiras.
- **Fonte única de verdade:** o objeto `DB`, entre `const DB = ` e `;\nconst ALL=`. **Esse delimitador é contrato**: não insira nada entre o fecho do DB e `const ALL=`.

### 2.1 Abas (9) — a aba "Geografia Clusters" não existe mais

| # | Aba (`data-p`) | Filtros | Combinações a revisar |
|---|---|---|---|
| 1 | Resumo Executivo (`exec`) | Segmento (4, exclusivo) | 4 seg × 3 ops = **12 cards** |
| 2 | Price Point (`price`) | Operadora (multi) · Segmento (multi + Todos) · Preço/GB mín-máx | Matriz por segmento |
| 3 | Comparativo (`cards`) | idem + ordenação | Cards por oferta |
| 4 | Dispersão (`disp`) | Segmento (multi, sem Todos) · Preço/GB com ◀ mín | **15 combinações de segmento** · gráfico + ranking custo/GB |
| 5 | Linha do Tempo (`timeline`) | Eixo Y (2) · Detalhe (3) · Operadora (multi) · Segmento (4) + matriz com filtros próprios (`f-tlm`) | 4 seg × 3 drills × 2 eixos |
| 6 | **Geografia** (`geo`) | Operadora (3, exclusivo) · Segmento (4, exclusivo) | **12 combinações: 11 visão padrão + 1 visão clusters (TIM + Pré, com mapa de oferta por DDD)** |
| 7 | **BTL · Mídia paga** (`btl`) | Canal (Google/Meta, multi) · Operadora (multi) | 3 canais × 4 recortes de operadora = **12 combinações** (§4.9) |
| 8 | Documentação (`parecer`) | — | Estática |
| 9 | Próximos Passos (`next`) | — | Checklist estático |

---

## 3. RESTRIÇÕES (inegociáveis)

1. **Layout congelado:** nada muda em `<style>`, classes, IDs, ordem das seções, estrutura de `innerHTML` gerado, cores ou convenções visuais. O `audit_radar.py --base` compara CSS, IDs e funções.
2. **Lógica congelada:** não reescreva funções. Exceção única: corrigir um **texto fixo** dentro de template literal (§5.3), trocando só o texto e preservando variáveis e tags.
3. **Não invente:** sem número, data, UF, DDD, SKU ou benefício que não esteja nos JSONs ou no material interno do usuário.
4. **Não apague histórico:** coletas antigas de `DB.hist` ficam para sempre. Exceção: **correção de base aprovada pelo usuário** (oferta que nunca existiu no mercado ou valor calculado que nunca foi coletado). Nesse caso, remover em **todas** as datas e declarar no relatório (precedentes: TIM Fit Anual 1.0 em 05/10; Claro Pós Família na v24).
5. **Não "melhore" o que não foi pedido:** sem refatoração, sem novos campos, sem reordenar arrays. Única exceção aprovada: o campo opcional `dep` (§4.7), criado na v24/v25 a pedido do usuário.
6. **Não preencha lacuna com a coleta anterior** sem declarar. Se uma operadora/segmento não foi coletado, o texto diz "sem coleta nova em DD/MM: valores repetidos de DD/MM" (precedente: Vivo Lite em 28/09).
7. **Não entregue arquivo parcial** no meio da sequência Claro → Vivo → TIM.
8. **Mudança de layout pedida pelo usuário** (ex.: BTL na v34/v35) é a única exceção ao layout congelado. Mexa **só na aba pedida**, prove que as outras abas não mudaram (hash do `innerHTML` de cada aba antes × depois) e declare no relatório os FAIL de estrutura do audit (CSS, IDs, funções) como **esperados**. Após a aprovação do usuário, a nova versão vira a `--base` das próximas auditorias.

---

## 4. ARQUITETURA

### 4.1 Mapa de dependências

```mermaid
flowchart TD
  J["JSONs da coleta"] --> DB["DB"]
  U["Material interno do usuário<br/>(time de Pré-Pago)"] --> CL["DB.clusters_pre_tim"]
  DB --> CAT["DB.controle / express / pos / pre"]
  DB --> HI["DB.hist"]
  DB --> RG["DB.regional"]
  DB --> ME["DB.meta"]
  CAT --> ALL["ALL"]
  ALL --> PP["Price Point"] & CMP["Comparativo"] & DSP["Dispersão"]
  HI --> HIST["HIST/HISTGB via histAt()"] --> TL["Linha do Tempo"]
  HIST --> MR["moveRows() de→para"] --> PP
  HI --> GDP["geoDeParaRows()"] --> GEO["Geografia · visão padrão"]
  RG --> GEO
  ME --> GEO
  CL --> GCL["Geografia · TIM + Pré (clusters)"]
  CAT -- "mktAt(): DB.pre na mesma recarga" --> GCL
  CAT -- "campo opcional dep" --> DEP["depRows() · linhas adicionais"] --> PP
  CO["CO_DATA (texto L)"] --> EX["Resumo Executivo"]
  ME -. "não lido: rodapé é texto F" .-> FOOT["Rodapé lateral"]
```

**Pontos que enganam:**
- **O rodapé lateral NÃO lê `DB.meta`.** É texto fixo. Atualize à mão (`Coleta <b>DD/MM/AAAA</b><br>27 UFs · N ofertas`, onde N = total do catálogo, **Pré incluído**: hoje 80 = `meta.ofertas`, na v26).
- **`CO_DATA` é ilha.** Não se atualiza sozinho.
- **`DB.hist` não guarda `dep`.** Mudança na regra de linhas adicionais **não aparece** na Linha do Tempo nem no De × Para da Geografia. Comunicar só pelo Resumo (`CO_DATA`) e pelos `bullets_seg` (§7.2).
- **A tabela "Oferta regional × mercado" da visão de clusters depende de `DB.pre`** pela função `mktAt(op, preco)`. Ela só mostra números (sem frase), então atualiza sozinha.
- **`geoDeParaRows()` compara as duas últimas chaves de `DB.hist`.** Snapshot incompleto = oferta aparece como "Despublicada" para o executivo.
- **`buildHist()`**: oferta que não existia na coleta anterior recebe o preço atual como se já existisse. Na Linha do Tempo, **oferta nova aparece como estável e oferta retirada some sem aviso.** Decisão de 05/10: a lógica fica como está; o texto da aba diz "Sem mudança de preço ou franquia nas ofertas que existiam nas duas coletas" e **nunca** "mercado estável/flat". Entradas e saídas são comunicadas no Resumo (`CO_DATA`) e no De × Para da Geografia.

### 4.2 Estrutura do `DB`

```js
DB = {
  controle|express|pos|pre: [oferta],
  regional: { tim|vivo|claro: { ufs, ufs_seg, bullets, bullets_seg, seg_card, plano, price, gb, reg_label, nacional } },
  meta: { coleta, ufs, ofertas, tim_coleta, vivo_coleta, claro_coleta, pre_coleta, claro_pos_missing, regional_excecoes },
  hist: { "YYYY-MM-DD": { "op|seg|plano|gb": preco } },
  clusters_pre_tim: { fonte, oferta, ddd_uf, capital_ddd, clusters: [ {id,nome,traducao,papel,cor,base,recarga,objetivo,publico,gb,preco,dias,beneficio_meses,ddds} ] }
}
```

**Objeto oferta** (todos os campos obrigatórios, exceto `dep`, que é opcional):

| Campo | Regra |
|---|---|
| `op` | `tim` \| `vivo` \| `claro` |
| `plano` | Nome exibido. Sufixo `(SP/SC/RN/CE)` = exceção de praça (§4.5). Nome com `NNGB` no fim é tratado por `planBase()` |
| `gb` | Franquia **total com bônus**, inteiro |
| `preco` | Número com ponto decimal (`58.99`). No Pré é a **recarga** |
| `etiqueta`, `toggle` | `""` se não houver |
| `comp`, `cobranded` | Arrays. `[]` se não houver |
| `offer` | Código estável (nid, SKU, uid, offer_plan_id) |
| `cluster` | Classificação manual (Base, Conteúdo, Fit, Prezão…) |
| `cpg` | **`round(preco/gb, 2)`**. Recalcular sempre que preço ou GB mudar |
| `seg` | Igual ao array que contém a oferta |
| `dep` *(opcional)* | Regra de linhas adicionais/dependentes. Formato e regras no §4.7. Sem regra publicada = **campo ausente** (nunca `{}` nem zeros) |

**`DB.hist`:** a chave embute o GB. Mudança de franquia muda a chave. `histAt()` tenta: (1) a chave exata; (2) a única chave com o mesmo `op|seg|plano`; (3) o radical `planBase` com o **mesmo preço**. Se o nome **e** o preço mudarem juntos, a oferta vira "despublicada + nova". Nesse caso, **reporte e pergunte** se é a mesma oferta.

### 4.3 Faixas de preço

```js
PC=[59,61,64,65,70,75,80,85,90,95,99,105,110]  // Controle (65 entrou na v33: Vivo YouTube Premium R$ 65 x Vivo +10GB R$ 64)
PE=[30,35,40,45,50,55,60,70,100,120]            // Controle Express (faixa 20 saiu na v23; 50 e 100 entraram na v33: Claro Flex Anual R$ 49,90 e R$ 99,90)
PP=[120,130,145,150,165,170,180,215,220,240,270,285,315,340,400,430,530] // Pós (235/290/345 saíram na v24 com o Claro Família)
PR=[15,20,25,30,35]                           // Pré (recarga)
```
- **Cada preço distinto de uma mesma operadora precisa de faixa própria.** Senão `nearest()` junta as duas e **a de menor GB some sem erro**.
- Exceção intencional: R$ 34,99 e R$ 35,00 (parcerias Claro) dividem a faixa 35.
- Faixa sem oferta = coluna vazia: remova a faixa.
- Se um preço novo ultrapassar o teto **ou ficar abaixo do piso** do segmento, revise também `AX`/`GRID` (`scatter`), `RG` (`dispSetRanges`) e os `min`/`max` dos sliders (`pmax`, `cpmax`, `tlpmax` = 530; `*gbmax` = 320). **Isso é exceção à regra de não tocar no JS: reporte no relatório.**
- `RG` atual em `dispSetRanges`: `controle:[45,120,20,70] · express:[20,125,15,85] · pos:[115,560,50,320] · pre:[15,40,5,30]` (preço mín, preço máx, GB mín, GB máx). `AX.express` = `[125,85]`. GB máx do Express subiu de 55 para 60 na v23 (Claro Flex 60GB) e de 60 para 85 na v33 (Claro Flex 80GB). O audit v17 falha se alguma oferta ficar fora do `RG`/`AX` do seu segmento.
- **Variações de linhas adicionais não entram nas faixas.** Elas não são ofertas; vivem só no tooltip (§4.7). Precedente: o piso do Express era R$ 25 e o TIM Fit Anual 1.0 (R$ 20) **sumia da Dispersão quando o ◀ mín era ligado**. Corrigido para 20 em 05/10.

### 4.4 Série temporal

`TL_WINDOW=2`: a Linha do Tempo compara as **duas últimas coletas** e anda sozinha. `WEEK_OFFERS` é o retrato de cada semana. `changedKeysFor()` marca mudança de preço **ou** GB.

### 4.5 Exceção de praça

Detectada pelo sufixo `(UF/UF)` no nome (`RE_UF`). Para criar uma exceção: nomear o plano nesse padrão **e** preencher `regional[op].ufs_seg[seg]`. Exceção **sem franquia em GB** (ex.: Claro Prezão com anúncio, só Aracaju/SE) **não entra no catálogo**. Ela vive só em `bullets_seg`, `ufs_seg` e `seg_card`.

### 4.6 Convenções visuais

Alta = verde (`--pos`) · Queda = vermelho (`--neg`) · Estável = cinza. GB âmbar = maior franquia no ponto. R$ verde = menor preço no ponto. Moeda sempre por `money()` ou no padrão `R$ 58,99` em texto.

> **Atenção semântica:** a cor segue **direção do número**, não "bom/ruim para a TIM". Corte de GB de concorrente = `dir:'down'` (vermelho) mesmo sendo bom para a TIM. O texto precisa deixar claro **de quem** é o movimento.

### 4.7 Linhas adicionais / dependentes (`dep`) — desde a v24/v25

**Primeiro princípio:** o site publica a **regra** (quantas linhas e quanto custa cada uma), não o preço final de cada combinação. Por isso o `DB` guarda a regra e o código calcula os totais. Se a Claro mudar a quantidade ou o preço por linha, **edite só o `dep`**: o tooltip recalcula sozinho.

```js
dep: { gratis: 2,            // linhas adicionais sem custo (inteiro ≥ 0)
       pagas: 3,             // máximo de linhas pagas, além das sem custo (inteiro ≥ 0)
       tipos: [ {nome:'Linha adicional', preco:55},
                {nome:'Dependente internet compartilhada', preco:29.99} ],  // preço por linha paga, /mês
       fonte: 'Site Claro, card Pós 200GB · Linhas adicionais (print de 14/10)' }
```

**Regras de cálculo (`depRows()`):**
| Regra | Fórmula |
|---|---|
| Linhas sem custo | Total = preço do titular. Linhas = 1 + n (n = 1…`gratis`) |
| Com k linhas pagas | Total = preço + k × menor preço de `tipos` **até** preço + k × maior preço (faixa, porque cada linha paga pode ser de qualquer tipo). Linhas = 1 + `gratis` + k (k = 1…`pagas`) |
| Leitura do site | "Você ainda pode adicionar até N linhas pagas" = pagas **somadas** às sem custo |
| Arredondamento | 2 casas, formatado por `money()` |
| Campo ausente ou inválido (não inteiro, negativo, `gratis+pagas=0`, `pagas>0` sem `tipos` válidos) | `depRows()` devolve `''`: tooltip igual ao de antes, **nada é inventado** |
| Formato antigo `{max, add}` (v24) | Aceito como `{gratis:0, pagas:max, tipos:[{nome:'Dependente', preco:add}]}`. Não usar em dado novo |

**Valores vigentes (v26, Claro Pós):**
| Plano | `gratis` | `pagas` | `tipos` | Fonte |
|---|---|---|---|---|
| Pós 50GB (R$ 124,90) | 0 | 1 | R$ 55 · R$ 29,99 | Print "Mais detalhes" (14/10) |
| Pós 50GB com GeForce NOW (R$ 164,90) | 0 | 1 | R$ 55 · R$ 29,99 | Print (14/10) |
| Pós 100GB (R$ 179,90) | 0 | 2 | Dependente R$ 55 | **A CONFIRMAR**: regra informada pelo usuário, sem print |
| Pós 150GB (R$ 239,90) | 1 | 2 | R$ 55 · R$ 29,99 | Print (14/10) |
| Pós 200GB (R$ 339,90) | 2 | 3 | R$ 55 · R$ 29,99 | Print (14/10). O usuário citou "+2"; o print diz 3. Vale o print |

**Por operadora:**
- **Claro:** regra por plano no `dep`. O JSON da coleta **não traz** esses dados; hoje vêm de print. A cada coleta, sem fonte nova, declarar "regra de linhas adicionais mantida de DD/MM". Evolução prevista: o `claro_pospago_scraper.py` ler a seção "Linhas adicionais" e gravar `gratis`, `pagas` e `tipos`.
- **Vivo:** Família 2 a 5 são **planos publicados** com linhas fixas e preço próprio. Ficam no catálogo como estão; **não** usar `dep` neles.
- **TIM:** o JSON do Pós tem `dependentes`, `quantidade_pessoas` e `preco_por_pessoa`, mas os valores **ainda não foram verificados**. Não preencher `dep` sem conferir.

**Proibido:** recriar "Claro Pós Família (N linhas)" como oferta do catálogo; calcular combinação acima do limite publicado; preencher `dep` com valor herdado sem marcar a `fonte` como "A CONFIRMAR".

---


### 4.8 Linha do Tempo — contrato de filtros (desde a v31)

**Primeiro princípio:** tudo que está acima da matriz na aba Linha do Tempo responde à **mesma pergunta**: *"o que mudou neste recorte?"*. Por isso usa **o mesmo recorte**.

| Filtro (`#f-tl`) | Gráfico | "O que mudou" | Nota da semana e contador |
|---|---|---|---|
| Operadora (multi) | filtra | filtra | filtra |
| Segmento (exclusivo) | filtra | **filtra** (até a v30 não filtrava) | **filtra** (até a v30 somava os 4 segmentos) |
| Eixo Y (Preço/GB) | muda a métrica | **não filtra**: a lista mostra preço **e** franquia | não filtra |
| Detalhe (Operadora/Preço/Plano) | muda o agrupamento | **não filtra** | não filtra |
| Semana selecionada | destaca a faixa | compara com a coleta anterior | idem |

- **Fonte única:** `tlScope(wIdx, changedKeys)` devolve `chg`, `novo`, `out` e `n`. Lista e contagens **sempre** saem dela. Não recalcular contagem em outro lugar.
- `tlIO(wIdx, ops, tipo, seg)`: o 4º parâmetro é opcional. Sem ele, o comportamento é o anterior.
- A matriz "Ofertas da semana selecionada" (`#f-tlm`) tem **filtros próprios** e fica fora deste contrato.
- **Tooltip do gráfico = conjunto de planos.** Uma linha pode representar 1 oferta (Plano) ou várias (Operadora = média; Preço = mesmo preço). Linhas com o **mesmo trajeto** ficam sobrepostas; o tooltip é montado pela **coordenada** (ponto ou trecho) e lista **todas** as ofertas que passam por ela, com GB · preço e de → para. Limite: 14 linhas no Plano, 6 por série nos demais (+N).
- Camadas do SVG: linhas → rótulos ▲/▼ → área de hover (`.tl-hit`, invisível, 14px) → pontos. **Não mudar a ordem**: o ponto precisa ficar por cima para manter o clique.
- Ao mexer na Linha do Tempo, testar **todas as combinações** do §8 (8 conjuntos de operadora × 4 segmentos × 3 detalhes × 2 eixos = 192) e checar: todo item de "O que mudou" pertence ao segmento e às operadoras ativas; nenhum `data-tip` sem `TIP`; nenhum `NaN`/`undefined`; no drill Plano, todo plano do segmento aparece em algum tooltip.

### 4.9 Aba BTL · Mídia paga — contrato (desde a v34/v35)

**Primeiro princípio:** BTL responde a **uma** pergunta: *"que oferta móvel o concorrente (ou a TIM) anuncia em mídia paga que é mais agressiva do que o site?"*. Tudo que não ajuda a responder isso fica fora.

| Item | Regra |
|---|---|
| Escopo | **Só oferta móvel** que caia em Controle, Controle Express, Pós-Pago ou Pré-Pago. **Fora:** fibra, casa (câmera, automação), empresas/CNPJ, aparelhos parcelados, convergência (fibra + móvel). Esses anúncios **não entram em `BTL_DATA`**; só a contagem `meta.fora` aparece na nota de escopo. Decisão de 16/11 (v35) |
| Fonte | Meta: CSV `*_ads.csv` + `*_cards.csv` (30 primeiros anúncios ativos por página). Google: CSV `todas_AAAA-MM-DD.csv` (busca "Ofertas \<operadora\>") |
| Ilha | `BTL_DATA` fica **fora** do `DB` (entre `const BTL_DATA=` e `;\nconst BTL_CANAL`). A aba só **lê** `DB.controle/express/pos/pre` para a referência do site |
| Anúncio | `{id, canal, op, cat:'movel', segs:[...], anunciante, dominio, oficial, pos, titulo, texto, desde, url, versoes, itens:[{k,p}]}`. `segs` = segmentos citados (um anúncio com Fit e Controle conta nos dois) |
| Oferta | `{k, op, grupo:'movel', nome, gb, cond, ref:{tipo, seg, planos}, flags}`. `ref.tipo`: `plano` (mesmo plano no site) · `proxima` (franquia mais próxima) · `entrada` (menor preço do segmento) · `nominal` (mesmo preço, a validar). `ref:null` = sem preço/franquia no anúncio |
| "Mais agressiva" | Regra única `btlAgg(p, gb, r)`: preço do anúncio **<** preço do site, ou **mais GB** com preço ≤ site. Igual ao site **não** entra. Cards, KPI e tabela usam a mesma função |
| Δ | Sempre contra o **preço cheio** do `DB`. Preço de portabilidade do site (`BTL_PORTIN`) aparece só como texto de apoio |
| Links | Meta: `ad_library_url` (anúncio exato) + link "Todos os anúncios ativos" por página (`meta.pages`). Google: Central de Transparência filtrada pelo **domínio** (a coleta não traz o ID do anúncio). Declarar isso na nota |
| Oferta só em anúncio | Se o anúncio está ativo, a oferta **existe**, mesmo fora do site (ex.: TIM Fit 20GB por R$ 20, fora do site desde 14/10). Registrar no `cond` "só em mídia paga", sem pendência |
| Pendências (`flags`) | Só fato verificável. Cada flag tem `flag_canais`: só aparece se todos os canais dela estão no filtro |
| Mix "Onde está a mídia paga" | Colunas = os 4 segmentos. Mostra **presença**, não verba (a Meta não dá investimento para anúncio comercial no Brasil) |

**Inventário D/L/F da BTL:** cards, KPIs, tabela, mix e links = **D** (saem de `BTL_DATA` + `DB`). `cond`, `flags`, `meta.obs` = **L** (reescrever a cada captura). Subtítulo do pane, notas das seções, comentário-cabeçalho do bloco JS = **F**.

**Teste obrigatório após editar a BTL:** 12 combinações (Canal: Google+Meta, só Google, só Meta × Operadora: todas, TIM, Vivo, Claro): sem NaN/undefined, nenhum `data-tip` sem `TIP`, KPI "mais agressivas" = nº de cards. E as **outras 8 abas com `innerHTML` idêntico** ao da versão anterior.

## 5. INVENTÁRIO DE CONTEÚDO — D / L / F / I

**Legenda:**
- **D** = determinístico. Sai do `DB` pelo código. Atualiza sozinho **se o DB estiver certo**.
- **L** = texto que exige leitura de LLM ou analista. Reescrever a cada coleta.
- **F** = texto fixo no HTML/JS. Não muda sozinho e pode ficar falso. Revisar a cada coleta.
- **I** = dado interno do usuário (clusters). Só muda com material novo.

### 5.1 Por aba e combinação de filtro

| Aba / combinação | Elemento | Tipo | Onde editar | O que fazer a cada coleta |
|---|---|---|---|---|
| **Resumo** · 4 seg × 3 ops | `dir`, `tag`, `head`, `metric`, `full` | **L** | `CO_DATA[seg][op][i]` | Reescrever pelas regras do §7.1 e §7.2 (só fato) |
| Resumo | Subtítulo "Base: coletas de 31/08, …" | **F** | `#pane-exec .sub` | Incluir a data nova |
| Resumo | Colunas de mês | **F** | `CO_MONTHS` | Hoje `['Outubro']`. Mês novo → **perguntar** (§6, Fase 3) |
| **Price Point** | Matriz, ★, tooltips, de→para | **D** | — | Conferir render |
| Price Point | Faixas | **D**/manual | `PC/PE/PP/PR` | §4.3 |
| Price Point | Subtítulo (cita "Vivo +10GB") | **F** | `#pane-price .sub` | Exemplo ainda existe? |
| Price Point | Tooltip "👥 Linhas adicionais" | **D** (a partir de `dep`, que é **manual**) | `DB[seg][i].dep` | Conferir se a regra mudou no site/JSON. Sem fonte nova: declarar "mantida de DD/MM" (§4.7) |
| **Comparativo** | Cards | **D** | — | Conferir |
| **Dispersão** | Gráfico, ranking, rótulo do eixo | **D** | `AX/GRID/RG` se o teto ou o piso mudar | Conferir as 15 combinações, com ◀ mín ligado e desligado |
| **Linha do Tempo** | Gráfico, "O que mudou", matriz, weeknote | **D** | — | Conferir |
| Linha do Tempo | Recorte de "O que mudou", nota da semana, contador e tooltips do gráfico | **D** | `tlScope()`, `buildTLChart()` | Conferir que seguem Operadora × Segmento do gráfico (§4.8) |
| Linha do Tempo | Aviso MVP "(28/09 → 05/10)" | **F** | `.tl-note` | Trocar as duas datas |
| Linha do Tempo | "Sem mudança de preço ou franquia nas ofertas que existiam nas duas coletas", selo "● sem mudança de preço/GB" e weeknote | **F** | `buildChanges`, `buildTimeline` | Não mexer. **Nunca** voltar para "estável (flat)" |
| Linha do Tempo | `${wk.lab} 2026` no weeknote | **F** | `buildTimeline` | Na primeira coleta de 2027, avisar (ano fixo) |
| **Geografia padrão** · 11 combinações | Validação (4 boxes + checklist base), mapa, De × Para | **D** | — | Conferir |
| Geografia padrão | Card: `plano`, `price`, `gb`, `reg_label` | **L** | `regional[op].seg_card[seg]` | Atualizar se mudou exceção ou família. Claro Pós: `plano` ainda diz "Claro Pós & Família"; manter até decisão do usuário |
| Geografia padrão | Bullet de linhas adicionais da Claro Pós | **L** | `regional.claro.bullets_seg.pos` | Precisa bater com os `dep` do catálogo |
| Geografia padrão | Bullets do card **e** do checklist (mesma fonte) | **L** | `regional[op].bullets_seg[seg]` | Reescrever com a data nova e os fatos novos |
| Geografia padrão | UFs com exceção (mapa ★) | **D/L** | `regional[op].ufs_seg[seg]` | Atualizar se a exceção mudou |
| Geografia padrão | Subtítulo "Há duas exceções: …" | **F** | `#geo-sub-std` | Recontar e reescrever se as exceções mudaram |
| **Geografia · TIM + Pré** | Cards de oferta por cluster, mapa de oferta por DDD, tabela × mercado, DDDs por cluster | **I + D** | `DB.clusters_pre_tim` | Só com material novo |
| Geografia · TIM + Pré | Subtítulo, selo, nota "Limites desta visão" e "Os 67 DDDs… classificados" | **F** | `#geo-sub-cl`, `buildGeoCl` | Só se o material mudar. O audit checa os 67 DDDs |
| Geografia · TIM + Pré | ~~Como ler · Leitura executiva · % da base e da recarga · "somam 99% e 98%"~~ | — | — | **Removidos na v16. Não recriar** (o audit falha se voltarem) |
| **Documentação** | Pipeline e princípios | **F** | `#pane-parecer` | Só se o processo mudar. Nota: o exemplo "Claro Pós 26/08" é antigo; não mexa sem pedido |
| **Próximos Passos** | "até a coleta de DD/MM" | **F** | `#pane-next .note` | Trocar a data |
| Próximos Passos | "cinco coletas reais (…)" | **F** | checklist | Número por extenso + lista de datas |
| Próximos Passos | Item "Aba Geografia Clusters" | **F** | checklist | **Desatualizado desde a v14**, ainda pendente de decisão. Proposta: "Visão por cluster de DDD na aba Geografia (TIM + Pré-Pago)" |
| **Rodapé lateral** | Data e nº de ofertas | **F** | `.side-foot` | Trocar. O audit checa |

### 5.2 Visão TIM + Pré-Pago: só fato

Decisão de 05/10, validada com o responsável de Pré-Pago: a visão mostra **qual oferta vale em cada DDD** e nada além disso.

| Elemento | Regra |
|---|---|
| Cards dos 4 clusters | Nome, papel, oferta (GB · R$ · dias · benefício), objetivo, público e nº de DDDs/capitais. **Sem % de base, % de recarga ou barra** |
| Mapa "Oferta por DDD" | Cada UF lista seus DDDs, pintados pela **oferta**. Clusters com a mesma oferta (GB + recarga + meses de benefício) dividem a mesma cor. Tooltip: DDD, oferta e cluster. Hoje são 3 ofertas: R$ 40 (16 DDDs) · R$ 30 com benefício de 3 meses (25 DDDs) · R$ 30 com benefício de 12 meses (26 DDDs) |
| Tabela "Oferta regional × mercado" | Só números, sem frase de leitura |
| Nota "Limites desta visão" | Sem menção a base ou recarga |
| **Proibido** | "Como ler", "Leitura executiva", frases como "acima da Vivo", "quase o dobro", "onde a TIM já é forte" fora do rótulo interno do cluster |

O `audit_radar.py` v16 checa: 67 DDDs únicos, todo DDD com UF e cluster, os 67 chips no mapa e a ausência dos textos removidos.

### 5.3 Como editar um texto F dentro de JS
Troque **apenas** a palavra ou data. Preserve `${…}`, tags `<b>`, aspas e crases. Depois, rode o audit com `--base`.

---

## 6. PROCESSO

### Fase 0 — Preparação e inventário
1. Ler este arquivo inteiro.
2. Extrair o `DB` pelo delimitador. Rodar `dashboard/audit/audit_radar.py` no HTML **vigente** para ter a linha de base (deve dar 0 FAIL).
3. Listar os JSONs recebidos: operadora × segmento × data. **Falta algum par operadora × segmento?** Avisar antes de seguir. Não preencher com a coleta anterior sem declarar.
4. Por arquivo: contar UFs (esperado 27). Menos de 27 = coleta incompleta, avisar.
5. Deduplicar por chave estável (nid/offer/SKU). Conteúdo diferente entre UFs = exceção de praça ou erro de coleta: **investigar e reportar, nunca escolher**.
6. Listar os planos com `dep` e a `fonte` de cada um. Recebeu print ou JSON com "Linhas adicionais"? Identificar **o plano** antes de aplicar (print sem nome de plano = perguntar; precedente: "Mais detalhes" do Pós 50GB em 14/10).

### Fase 1 — Atualização técnica, uma operadora por vez (Claro → Vivo → TIM)
Para cada operadora e segmento:
1. Casar a oferta do JSON com a do `DB` **pela chave estável**, nunca pelo nome.
2. Classificar o diff: **preço** · **franquia** · **composição/benefício** · **código** · **nova** · **despublicada** · **exceção de praça nova/encerrada** · **linhas adicionais** (`gratis`, `pagas` ou preço de `tipos`).
3. Aplicar no catálogo: `preco`, `gb`, `cpg` (recalcular), `comp`, `cobranded`, `etiqueta`, `toggle`, `offer` e, se houver fonte, `dep` (atualizar também a `fonte`).
4. Oferta nova: objeto completo com todos os campos. Despublicada: remover do catálogo (o histórico guarda).
5. Conferir faixas (§4.3).
6. Atualizar `meta.{op}_coleta` (e `pre_coleta` se o Pré foi coletado).
7. **Reportar o diff da operadora e pedir os JSONs da próxima.** A tabela do diff tem a coluna **Segmento por extenso**, e as perguntas seguem o §6.1.

### 6.1 Como pedir confirmação ao usuário (template obrigatório, desde 16/11)

**Primeiro princípio:** o usuário é humano, vai ler no chat e decidir rápido. Se ele precisar abrir o JSON, procurar o plano no dashboard ou adivinhar o segmento, a pergunta está errada e gera retrabalho manual. Precedente de 16/11: "Vivo YouTube. Mudaram nome, preço e código… exige confirmação (§4.2)" — não dizia o segmento nem o nome novo.

**Cada pergunta, numerada, neste formato:**

> **N. [Operadora] · [Segmento por extenso] · [plano como aparece no dashboard hoje]**
> - **O que mudou no site:** nome "Antigo" → "Novo" · código ABC → XYZ · R$ 85,00 / 55GB → R$ 65,00 / 55GB · benefício X → Y *(só os campos que mudaram; diga "igual" nos demais)*
> - **Onde vi:** arquivo + nº de UFs (ex.: `vivo_controle_2026-11-16.json`, 27 UFs) ou print
> - **Por que pergunto:** uma frase em português, sem só citar a seção (ex.: "nome, preço e código mudaram juntos; posso tratar como a mesma oferta ou como uma oferta que saiu e outra que entrou")
> - **Opção A — [nome curto]:** o que eu faço e como aparece no dashboard (Resumo, Linha do Tempo, De × Para)
> - **Opção B — [nome curto]:** idem
> - **Recomendo:** A ou B, com o motivo em uma frase

**Regras:**
- Segmento **sempre por extenso**: Controle, Controle Express, Pós-Pago, Pré-Pago. Nunca "Express" sozinho (ambíguo com Black A Express).
- Nome **antigo e novo** sempre explícitos quando houver troca de nome.
- Uma pergunta = um plano (ou um grupo homogêneo, listando todos os planos do grupo).
- Sem jargão de código na pergunta (nada de `histAt`, `planBase`, "chave do hist"). Se precisar citar uma regra, explique em uma frase o que ela faz.
- Dado faltante: diga **qual campo** falta e **o valor que proponho**, com a conta (ex.: "o JSON não traz o GB da versão +10GB; proponho 65GB = 55GB da base + 10GB").
- Decisão já registrada neste arquivo (§7.2, §10) **não** vira pergunta: aplique e cite o precedente no relatório.
- Respostas do usuário viram regra: registre no §10 no fim da sessão.

### Fase 2 — Fechamento do DB (após as três)
1. Criar `DB.hist["YYYY-MM-DD"]` com **todas** as ofertas do catálogo, chave `op|seg|plano|gb`. Snapshot 1:1 com o catálogo.
2. `meta.coleta`, `meta.ofertas` (= total do catálogo), `meta.regional_excecoes`.
   O snapshot **não** inclui variações de `dep` (não são ofertas).
3. Rodar o audit. Corrigir até **0 FAIL nas seções 1 a 5** antes de escrever qualquer texto.

### Fase 3 — Textos L (chapéu de analista)
1. **Mês novo?** Se a coleta é a primeira de um mês que não está em `CO_MONTHS`, **pare e pergunte**. Opções:
   (a) adicionar a coluna do mês (o grid cresce; cada `CO_DATA[seg][op]` ganha 1 célula);
   (b) manter uma coluna e trocar o rótulo.
   Isso muda o layout, então só o usuário decide.
2. `CO_DATA`: 12 cards, pelas regras do §7.2.
3. `regional[op].bullets_seg[seg]` e `seg_card[seg]`: 12 combinações, pelas regras do §7.3.
4. Visão de clusters: conferir §5.2. Se `clusters_pre_tim` recebeu material novo, atualizar `fonte` com a nova data.

### Fase 4 — Textos F
Percorrer a coluna **F** do §5.1, linha a linha. Para cada uma: atualizado · não precisa (com o motivo) · precisa de decisão do usuário.

### Fase 5 — Auditoria final
```bash
python dashboard/audit/audit_radar.py dashboard/NOVO.html --old-date DD/MM_ANTERIOR --base dashboard/HTML_ANTERIOR.html
```
- O audit **não** cobre todas as combinações da Dispersão e do eixo GB da Linha do Tempo. Conferir à parte: Dispersão nas 15 combinações de segmento (nº de pontos = nº de ofertas, com ◀ mín ligado e desligado) e Linha do Tempo nos 4 segmentos × 3 detalhes × 2 eixos (sem NaN).
- **O que o audit v17 cobre além da v16:** integridade de cada oferta (op, preço > 0, GB inteiro > 0, código e chave sem duplicata); KPIs da Dispersão (toda oferta dentro de `RG`/`AX` do segmento, `AX` coerente com o teto do `RG`, custo/GB recalculado); schema do `dep` e recálculo independente do tooltip (Python × `depRows()` no navegador); textos removidos que não podem voltar; aba Dispersão renderizada sem NaN e com contador numérico. **As 15 combinações da Dispersão com ◀ mín continuam sendo checagem manual.** Sem Chromium/Playwright, a seção de render vira WARN e o resto roda.
- **0 FAIL** obrigatório.
- Cada **WARN** de data antiga: classificar como **legítimo** (comparação de→para, ex.: "21GB → 20GB em 28/09") ou **corrigido**.
- WARN de faixa vazia: remover a faixa ou justificar.
- Depois, a **revisão de leitura executiva** (§8): abrir cada combinação e ler como um diretor leria.

### Fase 6 — BTL (depois do HTML do ATL fechado)
1. Ler os CSVs da Meta (`*_ads.csv`, `*_cards.csv`) e do Google (`todas_AAAA-MM-DD.csv`). Conferir: 30 anúncios ativos por página na Meta, ID sem duplicata, nº de anúncios Google por busca.
2. Classificar cada anúncio pelo texto + domínio + código de oferta do link. **Descartar** (só contar em `meta.fora`) fibra, casa, empresas, aparelhos e convergência.
3. Para cada oferta móvel: segmento, preço e GB citados, referência no site (§4.9) e condição (portabilidade, 12x, app).
4. Rodar `btlAgg()` mentalmente: cada card "mais agressiva" precisa bater com a conta à mão.
5. Toda divergência anúncio × site que admite duas leituras vira **flag** (só fato) e, se depende do usuário, pergunta no formato §6.1.
6. Testar as 12 combinações (§4.9) e provar que as outras abas não mudaram.

---

## 7. RÉGUA DE COMUNICAÇÃO (para não dar margem a interpretação errada)

### 7.1 Regras gerais
1. **Só fato, sem interpretação.** O executivo precisa bater o olho e entender **o que mudou**. Não escreva leitura de mercado: nada de "lidera", "liderando", "mais caro/mais barato das três", "menor franquia do mercado", "domina", "ameaça", "reforça valor", "funciona como estratégia". Esse tipo de frase gera desgaste com a área responsável quando o diretor lê.
2. **Formato padrão de mudança** (no `head`): `DD/MM – Produto - R$ X,XX/NGB, comunicado no site no período de DD/MM até DD/MM, com abrangência nacional.` Adapte só o necessário (ex.: troca de benefício: `05/10 – Claro Pós: Disney+ 3 meses no lugar de Amazon Prime 3 meses, com abrangência nacional.`). O período "até DD/MM" só entra se o usuário informar.
3. **Sujeito explícito.** "Claro troca…", nunca "troca de…".
4. **De → para com números** quando houver mudança de preço ou franquia. Nunca só "reduziu".
5. **Data da coleta em toda afirmação temporal.** "em 05/10", não "esta semana" nem "recentemente".
6. **Escopo geográfico explícito.** "com abrangência nacional", "nas 27 UFs" ou "só em SP, SC, RN e CE". Se o usuário confirmar a abrangência, use a dele.
7. **Verbos proibidos:** "lançou" (use "passou a publicar"), "estratégia de", "reagiu a", "para competir com".
8. **Sem comparação entre operadoras no Resumo.** Cada card fala só da própria operadora.
9. **Pré-Pago = recarga**, com validade em dias. Não chamar de mensalidade.
10. **Ambiguidades conhecidas:** "Express" é segmento (Controle Express) **e** sufixo de plano (Black A Express, Light Express). Diga qual.
11. **Lacuna declarada.** "Sem coleta nova em DD/MM: valores repetidos de DD/MM".
12. Português BR, sem jargão de TI no texto executivo (nada de "nid", "SKU", "node_id", "chave", "snapshot" em `head`/`metric`/`full`).
13. Formato BR: `R$ 1.234,56`, `45GB`, datas `DD/MM`.
14. **Curto.** `head` em uma linha de leitura; `metric` com a posição atual; `full` em 2 ou 3 blocos.

### 7.2 `CO_DATA` — regra de estado
| Situação | `dir` | `tag` | `head` |
|---|---|---|---|
| Nada mudou | `flat` | `Sem alterações` | Posição atual: "Entrada em R$ 58,99 com 45GB" |
| **Só nome ou código mudou** (oferta igual para o cliente) | `flat` | `Sem alterações` | Posição atual. **Manter o nome antigo no `DB` e no `DB.hist`**, para não gerar "despublicada + nova". Não citar no `full`. Precedente: TIM Controle → "TIM Controle Smart" (05/10) |
| Queda de preço | `down` | "−R$ X …" | Formato padrão do §7.1 |
| Alta de preço | `up` | "+R$ X …" | idem |
| Mais GB | `up` | "+NGB no …" | idem |
| Menos GB | `down` | "−NGB no …" | idem |
| Oferta nova | **`flat`** | "Nova oferta" | Formato padrão do §7.1 (ex.: "05/10 – TIM Controle FIT - R$ 20,00/20GB, …") |
| Oferta retirada | `flat` | "Oferta retirada" | "DD/MM – Produto: sai o …" |
| Troca de benefício | `flat` | "Troca de benefício" | Formato padrão do §7.1 |
| Mudança em linhas adicionais (`dep`) | `flat` | "Linhas adicionais" | "DD/MM – Claro Pós 150GB: linhas pagas de 2 para 3, com abrangência nacional." De → para com números, como no §7.1 |
| Correção de base (oferta que nunca foi veiculada) | `flat` | `Sem alterações` | Posição atual. Remover do `DB.hist` em todas as datas e declarar no relatório. Precedente: TIM Fit Anual 1.0 (14/10) |
| **Nome e estratégia mudaram** (benefício/parceria diferente, mesmo que GB parecido) | `flat` | `Nova oferta` (+ `Oferta retirada` no `full`) | Tratar como **saída da antiga + entrada da nova**, não como queda de preço. Precedente: Vivo Controle YouTube Lite (R$ 85) → YouTube Premium (R$ 65), 16/11: "se não existe mais a estratégia com YouTube Lite, a oferta saiu" |
| **Só o nome mudou** e preço, GB, composição e código continuam iguais | `flat` | `Sem alterações` | Mesma regra da linha "Só nome ou código". Reconfirmado em 16/11 para TIM Controle → "TIM Controle Smart": a troca de nome é irrelevante para o cliente e para o executivo |
| **Site passou a ter toggle Anual/Mensal** no mesmo card | `flat` | `Nova oferta` (anual) | O **mensal** continua sendo a oferta do histórico; o **anual** entra como **oferta própria** com sufixo " Anual" e `toggle` "Anual (X% de desconto)", como Vivo Lite Anual e TIM Fit Anual. Se o scraper só lê um lado do toggle, usar o print do usuário para o outro e declarar. Precedente: Claro Flex, 16/11 |
| **GB com o nome embutido mudou** (ex.: "Claro Pós 110GB" agora tem 150GB) | conforme preço/GB | conforme preço/GB | **Decisão A**: renomear só o **rótulo** em todas as datas do `DB.hist`, mantendo preço e GB antigos de cada coleta. Se o nome novo colidir com outro plano da mesma operadora, diferenciar (ex.: "Claro Controle 55GB GeForce"). Aplicado em Controle, Flex, Pós e Prezão em 16/11 |

- Movimentos mistos (preço e GB): `dir` pelo **preço**; a `tag` cita os dois.
- Movimento com **mais de uma coleta de idade** e sem mudança nova → volta a "Sem alterações".
- `metric`: posição atual, curta, com a data da coleta quando não houver mudança.
- `full` em 2 ou 3 blocos `<div class="tiprow"><b>Rótulo</b><i>texto</i></div>`: **O que mudou · Posição hoje · [Exceção de praça]**. **Não existe mais o bloco "Leitura".**

### 7.3 `bullets_seg` e `seg_card`
- 3 a 5 bullets: (1) cobertura e data ("varrido nas 27 UFs em DD/MM"); (2) catálogo resumido (nº de ofertas, faixa de preço/GB); (3) movimento da semana ou "mesmos preços e franquias"; (4) exceção de praça, se houver. **Mesma régua do §7.1: só fato.**
- Oferta confirmada como nacional pelo usuário **não** entra como exceção nem em `ufs_seg`.
- Os bullets aparecem **duas vezes** na tela (checklist da Validação e card). Escreva para funcionar nos dois lugares.
- `seg_card.price`: "Sem exceção" ou "N exceção(ões)". `seg_card.gb`: UFs da exceção ou "—". Precisam bater com `ufs_seg`.
- Linhas adicionais: descrever a **regra** ("1 sem custo e até 2 pagas; linha paga a R$ 55 ou R$ 29,99"), nunca listar totais. Totais ficam no tooltip.

---

## 8. REVISÃO DE LEITURA EXECUTIVA (checklist humano após o audit)

Para **cada** combinação, abra a tela e responda **sim** às perguntas:

| Onde | Perguntas |
|---|---|
| Resumo, 12 cards | A tag, a cor e a manchete dizem a mesma coisa? Fica claro quem mexeu? Algum número diverge da Price Point? **Algum card interpreta, compara operadoras ou cita troca só de nome/código?** |
| Price Point, todos os segmentos | Nenhuma coluna vazia? Nenhuma oferta sumiu (compare a contagem com o catálogo)? |
| Price Point, tooltips com `dep` | Cada plano com `dep` mostra "👥 Linhas adicionais" com o nº certo de linhas e as faixas de preço? Plano sem `dep` **não** mostra o bloco? |
| Dispersão, 15 combinações | Nº de pontos = nº de ofertas, com e sem ◀ mín? Alguma oferta fora do eixo? |
| Linha do Tempo, 4 segmentos × 3 detalhes × 2 eixos | Sem NaN? Mudanças de preço/GB listadas? Nenhum texto diz "estável (flat)"? Ofertas novas e retiradas estão no Resumo? |
| Linha do Tempo · "O que mudou" × filtros | Com **um** segmento e **uma** operadora, a lista só traz esse par? A linha "Recorte:" mostra o filtro certo? O nº do contador = nº de itens da lista? Passando o mouse numa linha com planos sobrepostos, o tooltip lista **todos**? |
| Geografia, 11 visões padrão | O De × Para bate com o diff? Algum "Despublicada" falso por erro de chave? Os bullets e o card citam a data nova? O subtítulo ainda conta as exceções certas? |
| Geografia · TIM + Pré | O mapa mostra os 67 DDDs? Nenhum % de base/recarga, "Como ler" ou "Leitura executiva" voltou? |
| Próximos Passos e rodapé | Datas e contagens atualizadas? |
| BTL, 12 combinações (§4.9) | Só oferta móvel? Nenhuma menção a fibra, casa, empresas ou convergência? Cada card tem link? O KPI "mais agressivas" = nº de cards? As pendências são só fato? |
| Global | Nenhuma frase permite duas leituras (§7.1)? Nenhum texto com "esta semana" ou "recentemente"? |

---

## 9. FORMATO DE ENTREGA

1. **HTML** `dashboard/dashboard-competitive-br-v{N+1}-{DDMM}.html`. Nunca sobrescrever o anterior.
2. **Relatório** (no chat), nesta ordem:
   - **Resultado em uma frase** (ex.: "Coleta de 05/10 aplicada: 3 movimentos (Claro Pré, Vivo Controle, TIM Pós), 0 FAIL no audit.").
   - **Diff de dados** em tabela: Operadora · **Segmento por extenso** · Plano (nome no dashboard) · Tipo · De · Para (incluir mudanças de `dep`). Troca de nome: mostrar **nome antigo → nome novo** na própria linha.
   - **Linhas adicionais:** planos com `dep`, fonte de cada um e quais seguem "A CONFIRMAR".
   - **Textos L alterados**: lista de `CO_DATA[seg][op]` e `regional[op].*[seg]` tocados.
   - **Textos F**: atualizados / sem alteração necessária / pendentes de decisão.
   - **Saída do audit**: contagem de FAIL e WARN, com a justificativa de cada WARN.
   - **Pendências e perguntas** (mês novo, frase de cluster quebrada, oferta ambígua, coleta faltante), **cada pergunta no template do §6.1**.
   - **BTL** (se houve captura): nº de anúncios móveis por canal, cards "mais agressivas", pendências novas e prova de que as outras abas não mudaram.

---

## 10. ARMADILHAS JÁ VISTAS (histórico)

| Caso | Lição |
|---|---|
| Faixa R$ 50 vazia no Controle | Ao sair a última oferta de uma faixa, remover a faixa |
| TIM Controle nid 182766 → 181976 | Só código mudou: Resumo continua "Sem alterações", mas registre no `full` |
| Vivo Família 120 → 130GB | A chave do hist muda; `histAt()` resolve pelo nome único |
| Claro Prezão 21GB → 20GB (nome com GB) | Resolvido por `planBase()` + mesmo preço. Se preço e nome mudarem juntos, perguntar |
| Vivo Lite sem coleta em 28/09 | Declarar "valores repetidos de 21/09" |
| Prezão com anúncio (só SE, sem GB) | Fica fora do catálogo; vive em `bullets_seg`, `ufs_seg` e `seg_card` |
| Aba Geografia Clusters → Geografia (v14) | Visão ativada por `buildMap` quando o filtro é TIM + Pré. Não recriar a aba |
| Erro de extração reconciliado (TIM 21/09) | Corrigir em todas as datas do hist e **declarar no `full`** que é correção de base, não movimento de mercado |
| "Vivo Pré segue liderando o topo" (28/09 e 05/10) | Frase de interpretação gera desgaste com a área. Card vira só fato: "Vivo Pré: 5GB a 25GB, recargas de R$ 20 a R$ 30" |
| TIM Controle → TIM Controle Smart (05/10) | Mudança sistêmica, mesma oferta: "Sem alterações" e nome antigo mantido no `DB` |
| TIM Fit Anual 1.0 visto em 23 UFs pelo scraper (05/10) | Usuário confirmou abrangência nacional: vale a confirmação, sem exceção de praça |
| Vivo Lite Anual 35GB "Exclusivo clientes Pré" (05/10) | Scraper não captura a exclusividade e chama de "Mensal". Conferir no print/site e registrar na `etiqueta` e no `toggle` |
| Fit Anual 1.0 (R$ 20) sumindo da Dispersão (05/10) | Piso do `RG` do Express estava em 25. Preço novo abaixo do piso = ajustar `RG` |
| "Mercado estável (flat)" na Linha do Tempo (05/10) | A aba não vê entradas/saídas. Texto neutro fixo; não voltar para "flat" |
| Leitura executiva e % de base/recarga nos clusters (05/10) | Removidos a pedido do Pré-Pago. Não recriar |
| Claro Flex com GB novo e nome antigo (13/10) | Nome novo colidia com o nome do vizinho no hist e gerava queda de preço falsa. Decisão A: renomear só os **rótulos** do Flex em todas as datas, mantendo preço e GB antigos |
| Vivo Família 130 → 120GB (13/10) | Bônus de 10GB retirado; nome único, `histAt()` resolveu sozinho |
| TIM Fit Anual 1.0 "retirado" em 13/10 | Usuário informou que a oferta nunca foi veiculada (erro de estratégia). Correção de base: removido do hist de 05/10, card "Sem alterações" |
| Claro Pós Família (2/3/4 linhas) como planos fixos (até v23) | Eram valores calculados, não coletados, e o de 4 linhas passava do limite publicado. Saíram do catálogo e do hist; viraram `dep` no tooltip (§4.7) |
| Claro Pós 200GB: usuário disse "+2 pagas", print diz 3 (14/10) | Vale o print. Na divergência, registrar e confirmar com o usuário |
| Print "Mais detalhes" sem nome do plano (14/10) | Não aplicar até identificar o plano. Era o Pós 50GB sem GeForce |
| `audit_radar.py` v14 checava "somam 99% e 98%" (removido na v16) | FAIL falso. Na v17, a checagem foi invertida: falha se o texto **voltar** |
| "O que mudou" listando Vivo Controle com o filtro em Pós-Pago (v30, 03/11) | O bloco aplicava só a operadora, não o segmento; o contador somava os 4 segmentos. Corrigido na v31 com `tlScope()` como fonte única (§4.8) |
| Plano Vivo Pós "invisível" no gráfico por GB (v30, 03/11) | 6 planos com o mesmo trajeto (60GB → 65GB) ficavam sobrepostos e o hover mostrava só 1, e só no ponto. Na v31 o tooltip vale na linha e no ponto e lista todos os planos do trecho |
| "Preciso da sua confirmação" sem segmento e sem nome novo (16/11) | O usuário não sabia de qual segmento se tratava nem qual era o nome novo, e teria de abrir o JSON. Criado o template obrigatório do §6.1 |
| Vivo Controle YouTube Lite → YouTube Premium (16/11) | Nome, preço e código mudaram e a parceria mudou: **oferta retirada + nova oferta**, não queda de preço. GB da versão +10GB não vinha no JSON: usuário aprovou 65GB (55GB + 10GB) |
| TIM Controle → "TIM Controle Smart" de novo (16/11) | Mesmo nid, preço, GB e composição: **mesma oferta**, nome antigo mantido. Só o selo "Melhor oferta" passou para ele. Não perguntar de novo |
| Claro Flex com toggle Anual/Mensal (16/11) | O scraper leu só o preço **anual** e o rotulou como o do card. Mensal veio do print do usuário. Anual entrou como 4 ofertas próprias. Pendência no scraper: ler os dois lados do toggle |
| Vivo Lite 45GB a R$ 40 rotulado "Mensal" pelo scraper (05/10 e 16/11) | É o **Anual** (12x). Erro recorrente do scraper: conferir pelo preço, não pelo rótulo |
| Vivo Pós em AC, RO e RR com "25GB + 16GB" (16/11) | Erro de leitura do scraper: total do card e benefícios da mesma oferta iguais às demais UFs. Sem exceção de praça |
| JSON do TIM Pós chama Família e Família VIP de "TIM Black Plus" (16/11) | Casar pelo nid, nunca pelo nome. Nomes do `DB` mantidos |
| Comentário CSS com `*/` dentro do texto (v34) | Fechou o comentário antes da hora e a regra seguinte (`.btl-ag` grid) foi ignorada sem erro. Comentário CSS nunca contém `*/` nem `/*` no meio |
| TIM Fit 20GB por R$ 20 em 19 anúncios Meta (16/11) | Fora do site desde 14/10, mas anúncio ativo = oferta existe **só em BTL**. Sem pendência; nota "só em mídia paga" no card |
| Domínio lojavirtualtim.com.br (anúncios Google da TIM) | **Não abre na rede TIM.** Não pedir ao usuário para conferir por esse link; a pendência diz que o preço não foi conferido na página de destino |
| Fibra e convergência na aba BTL (até a v34) | Removidos na v35 a pedido do usuário: a área não é dona do projeto de convergência. BTL = só móvel (§4.9). Não recriar |
| Arquivo anexado não era a última versão entregue (16/11) | O usuário anexou a v34 anterior às correções da BTL. Antes de editar, conferir se as últimas decisões já estão no HTML anexado; se não, reaplicar e declarar no relatório |
| Seleção do Chromium no `audit_radar.py` | A ordem é: argumento `--chromium`; variável `RADAR_CHROMIUM`; `/opt/pw-browsers/...` se o executável existir; por fim, Chromium padrão do Playwright. Use `--chromium` ou `RADAR_CHROMIUM` para priorizar um executável específico. |

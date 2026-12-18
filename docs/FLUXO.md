# Fluxo de coleta e atualizacao

```mermaid
flowchart LR
    S["Scrapers<br/>run_scrapers.py"] --> O["Outputs<br/>JSON / CSV por operadora"]
    O --> C["Atualizacao faseada<br/>Claro"]
    C --> V["Atualizacao faseada<br/>Vivo"]
    V --> T["Atualizacao faseada<br/>TIM"]
    T --> A["Auditoria<br/>dashboard/audit/audit_radar.py"]
    A --> H["HTML atualizado"]
    H --> D["Entrega<br/>HTML + relatorio"]
```

O fluxo detalhado, as entradas esperadas, as regras por fase e o formato do
relatorio estao na [skill de atualizacao](../dashboard/skill/Skill-atualizar-dash-v19.md).

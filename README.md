# Comparador de preços de supermercado

## Fase 1: teste de viabilidade

Recolhe 10 produtos do Continente e do Pingo Doce a partir do GitHub Actions e responde a uma pergunta: os sites deixam-nos ler os preços a partir destes servidores?

### Como correr

1. No GitHub, separador **Actions** → "Fase 1 - teste de viabilidade da recolha" → **Run workflow**.
2. Ao terminar (~2 a 5 min), o resumo aparece na página da execução.
3. O HTML bruto de cada página fica em **Artifacts → resultados-fase1**, para afinar os extratores.

### Regras que o script segue

- Lê o `robots.txt` de cada mercado e não pede nada que ele proíba.
- Descobre produtos pelos sitemaps, não pela pesquisa (a pesquisa do Continente está proibida no robots.txt).
- Faz uma pausa de 3 s entre pedidos e identifica-se com um user-agent próprio.
- Se detetar bloqueio (403, 429, captcha), regista e para esse mercado, sem tentar contornar.

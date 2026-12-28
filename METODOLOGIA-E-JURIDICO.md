# ⚖️ Metodologia, Fontes Oficiais & Blindagem Jurídica

> **Projeto:** Legislativo Wrapped (Exercício 2026)  
> **Natureza:** Ferramenta cívica independente de visualização e análise estatística de dados públicos abertos (Lei de Acesso à Informação — Lei nº 12.527/2011).  
> **Princípio Editorial:** Transparência algorítmica total. Nenhum valor é inventado; toda métrica separa explicitamente **dado oficial** de **estimativa** e de **sinalização estatística**.

---

## 1. Fontes Oficiais Utilizadas (100% Dados Abertos)

Todos os números do site são gerados de forma determinística pelo script [`pipeline/build_2026.py`](./pipeline/build_2026.py) diretamente a partir dos portais oficiais da Câmara dos Deputados e do Senado Federal:

| Dado | Casa | Fonte Oficial | Natureza |
| :--- | :--- | :--- | :--- |
| **Despesas da Cota Parlamentar (CEAP)** | Câmara | `https://www.camara.leg.br/cotas/Ano-2026.csv.zip` | Dado oficial (recibo a recibo) |
| **Cadastro de Deputados (Legislatura 57)** | Câmara | `https://dadosabertos.camara.leg.br/api/v2/deputados` | Dado oficial |
| **Secretários Parlamentares (Assessores)** | Câmara | Portal de Dados Abertos (`funcionarios`) | Dado oficial (snapshot na data de coleta) |
| **Proposições Legislativas, Autores e Temas** | Câmara | `dadosabertos.camara.leg.br/arquivos/proposicoes*` | Dado oficial |
| **Despesas da Cota Parlamentar (CEAPS)** | Senado | `https://www.senado.leg.br/transparencia/LAI/verba/despesa_ceaps_2026.csv` | Dado oficial (recibo a recibo) |
| **Cadastro de Senadores (Legislatura 57)** | Senado | `https://legis.senado.leg.br/dadosabertos/senador/lista/` | Dado oficial |
| **Servidores Comissionados / Gabinetes** | Senado | Portal da Transparência / LAI (`secrh`) | Dado oficial (snapshot na data de coleta) |
| **Matérias Legislativas (PL, PEC, PLP)** | Senado | `https://legis.senado.leg.br/dadosabertos/processo` / `materia` | Dado oficial |

> **Janela de consolidação (regra dos 90 dias):** Pela regulamentação interna das Casas, parlamentares têm até **90 dias** após a realização da despesa para apresentar documentos comprobatórios de reembolso. Portanto, dados de dezembro de 2026 seguem em consolidação oficial até **março de 2027**. A data exata da última extração fica estampada no topo da página.

---

## 2. Separação Rigorosa: Dado Oficial vs. Estimativa

Para evitar qualquer contestação factual ou pedido de direito de resposta em lançamento independente:

1. **Cota Parlamentar (CEAP / CEAPS):** **100% oficial.** Soma exata dos valores líquidos reembolsados constantes nos arquivos oficiais de despesas.
   - *Nota técnica sobre o exercício 2026 na Câmara:* A base oficial da Câmara (`Ano-2026.csv.zip` e API v2) passou a exportar `vlrLiquido` com sinal negativo para despesas não-SIGEPA cujo `vlrDocumento > 0` (mantendo o módulo exato `vlrDocumento - vlrGlosa`), enquanto estornos reais de passagens SIGEPA trazem `vlrDocumento < 0`. O pipeline trata essa anomalia determinísticamente: contabiliza recibos reais com `vlrDocumento > 0` usando `abs(vlrLiquido)` e **abate os estornos/bilhetes cancelados (`vlrDocumento < 0`)** do total líquido do parlamentar e da rubrica de passagens aéreas, evitando inflar gastos com voos cancelados.
2. **Subsídio Parlamentar (Salário Base):** **Referência legal oficial** fixada pelo Decreto Legislativo nº 172/2022 (atualização escalonada até R$ 46.366,19/mês brutos a partir de fev/2025, com 13º salário). Aplicado apenas a titulares em exercício no ano, sinalizado como *referência legal bruta*.
3. **Auxílio-Moradia / Imóvel Funcional:** **NUNCA presumido.** Diferente da V1 (que aplicava fallback fixo de R$ 51.036 mesmo para parlamentares que não recebem auxílio ou usam imóvel funcional), a V2 **não injeta auxílio-moradia padrão** quando não há registro explícito — exibe `Não informado na base` ou apenas o valor oficial efetivamente reembolsado na rubrica correspondente.
4. **Custo da Equipe de Gabinete (Verba de Gabinete):** Quando a base de RH fornece apenas a lista nominal de cargos sem folha individual consolidada, o valor é rotulado explicitamente como **Estimativa de Teto/Referência** (separado da CEAP oficial) e nunca somado sem aviso visual claro.
5. **Titulares vs. Suplentes:** O filtro padrão isola **Titulares em Exercício** para que suplentes com poucos dias de mandato não distorçam médias per capita de estados ou partidos. O usuário pode alternar para `Com Suplentes` a qualquer momento.

---

## 3. Critério Estatístico de Notas Fora do Padrão (Atipicidade ≠ Irregularidade)

Uma nota fiscal marcada como **estatisticamente atípica** **NÃO significa irregularidade, fraude ou ilegalidade**. Significa exclusivamente que seu valor se distancia da distribuição típica de recibos naquela mesma **Casa** e **rubrica**.

### Fórmula Determinística (V2 — Sem Contradição)
Para cada par `(Casa, Rubrica)` com pelo menos 10 notas válidas no exercício:
- Calcula-se a **mediana** ($M$), a **média** ($\mu$) e o **desvio-padrão** ($\sigma$).
- Para cada recibo de valor $v > 0$:
  - `multiplo = v / M` (quantas vezes acima do valor mediano da mesma rubrica na mesma Casa).
  - `z_score = (v - mu) / sigma` (desvios-padrão acima da média da mesma rubrica na mesma Casa).
- Uma nota entra no destaque de **Atipicidade Estatística** quando cumpre **rigorosamente** um critério declarado e transparente:
  - **Critério Primário (`Z-Score ≥ 3.0`):** desvio extremo em relação à média nacional da rubrica naquela Casa; **OU**
  - **Critério Secundário (`Múltiplo ≥ 5x a mediana` e valor ≥ R$ 2.000):** recibo muito acima do valor típico da categoria.
- Na interface, cada nota exibe uma **tag explícita** do critério acionado (`Z-Score ≥ 3` ou `≥ 5x mediana`), eliminando a contradição da V1.

### Enquadramento Regulamentar Separado por Casa
- **Câmara dos Deputados:** cita exclusivamente o **Ato da Mesa nº 43/2009** e alterações (CEAP), mapeado por rubrica exata (`COMBUSTÍVEIS`, `DIVULGAÇÃO`, `PASSAGENS`, `LOCAÇÃO DE VEÍCULOS`, `CONSULTORIAS`, etc.).
- **Senado Federal:** cita exclusivamente o **Ato da Comissão Diretora nº 3/2018** e alterações (CEAPS), respeitando o fato de que a rubrica `LOCOMOÇÃO, HOSPEDAGEM, ALIMENTAÇÃO, COMBUSTÍVEIS E LUBRIFICANTES` agrupa despesas distintas (nunca aplicando regras de teto de combustível da Câmara a hospedagens do Senado).

---

## 4. Classificação Legislativa (Estruturante vs. Simbólico)

A classificação de proposições (`PL`, `PEC`, `PLP`) usa heurística textual 100% determinística e auditável sobre a **ementa oficial**:
- **Simbólico / Homenagem:** ementas cujo objeto principal é instituição de data comemorativa (`"institui o dia nacional"`, `"dia de"`), concessão de título de `"capital nacional"`, denominação de logradouro/rodovia/obra pública (`"denomina"`, `"dá o nome"`), inscrição no Livro dos Heróis e Heroínas da Pátria ou concessão de título de patrono/honraria.
- **Estruturante / Substantivo:** demais `PLs`, `PECs` e `PLPs` (alteração de códigos, leis federais, orçamento, políticas públicas, tributação, direitos e regulação).

---

## 5. Checklist de Segurança Jurídica para Lançamento Independente

- [x] **Zero juízo de valor ou acusação:** nenhum termo como *"corrupto"*, *"desvio"*, *"farra"*, *"ilegal"* ou *"superfaturado"*. Usar termos descritivos e estatísticos: *"maior volume reembolsado"*, *"acima da mediana da categoria"*, *"recibo estatisticamente atípico"*.
- [x] **Link direto à fonte primária:** todo recibo e todo projeto de lei leva para a página oficial da Câmara ou do Senado onde o cidadão confere o documento original.
- [x] **Sem uso indevido de marca de terceiros:** removida qualquer referência a `"Spotify"` ou `"Spotify Design System"` da interface pública.
- [x] **Canal de Retificação visível:** modal de Metodologia informa como qualquer cidadão ou assessoria parlamentar pode reportar divergência de dados para reprocessamento imediato contra a fonte oficial.
- [x] **Aviso de atualização / 90 dias:** banner no topo deixa explícita a data de extração e o prazo regulamentar de prestação de contas.

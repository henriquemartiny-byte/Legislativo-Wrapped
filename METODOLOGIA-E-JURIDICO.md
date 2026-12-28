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

## 2. Somente Dados Oficiais (Zero Valores Estimados ou Inventados — V2.3)

Após auditoria adversarial (Vogon Jurídico), **eliminamos 100% de valores estimados ou multiplicadores artificiais**:

1. **Cota Parlamentar (CEAP / CEAPS):** **100% oficial.** Soma exata dos valores líquidos reembolsados constantes nos arquivos oficiais de despesas.
   - *Nota técnica sobre o exercício 2026 na Câmara:* A base oficial da Câmara (`Ano-2026.csv.zip` e API v2) passou a exportar `vlrLiquido` com sinal negativo para despesas não-SIGEPA cujo `vlrDocumento > 0` (mantendo o módulo exato `vlrDocumento - vlrGlosa`), enquanto estornos reais de passagens SIGEPA trazem `vlrDocumento < 0`. O pipeline trata essa anomalia determinísticamente: contabiliza recibos reais com `vlrDocumento > 0` usando `abs(vlrLiquido)` e **abate os estornos/bilhetes cancelados (`vlrDocumento < 0`)** do total líquido do parlamentar e da rubrica de passagens aéreas.
   - *Contexto Regional (Teto por UF na Câmara):* A cota mensal oficial varia de **R$ 41.612,55/mês (DF)** a **R$ 58.474,70/mês (RR)** conforme o custo de passagens aéreas até Brasília. O site exibe o percentual frente à cota anual da UF (`12 × cota mensal`) para eliminar distorções regionais no ranking nacional.
2. **Equipe de Gabinete (Sem Folha Inventada):** Exibimos apenas a **contagem oficial e relação nominal** de servidores lotados diretamente no gabinete — filtrando estritamente `codGrupo = 6` (*Secretário Parlamentar*, teto legal de 25 por gabinete na Câmara, excluindo CNEs de Mesa/Lideranças) e lotação direta `Gabinete do Senador(a)` no Senado. **Não multiplicamos cargos por salários médios estimados.**
3. **Subsídio & Auxílio-Moradia:** Não exibimos nem presumimos folha salarial individual ou auxílio-moradia padrão (pois licenças sem vencimento, uso de imóvel funcional ou exercício parcial distorceriam valores fixos).
4. **Projetos de Lei (Escopo Explícito):** Contabiliza exclusivamente `PL`, `PEC` e `PLP` protocolados como **primeiro autor** no exercício. Toda tela exibe o aviso de que a métrica **não inclui relatorias, emendas, coautorias, requerimentos ou atuação em comissões**, e que a separação entre *Leis Gerais* e *Datas/Títulos* é um filtro textual automático sem avaliação de mérito.
5. **Filiação Partidária (Janela Partidária 2026):** Reflete a legenda vigente no cadastro oficial na data da coleta; despesas anteriores a eventual troca de partido permanecem vinculadas ao histórico do parlamentar.
6. **Titulares vs. Suplentes:** O filtro padrão isola **Titulares em Exercício** para evitar que suplentes com poucos dias de mandato distorçam médias per capita.
7. **Base Legal & Canal de Retificação:** Fundamentado na **Lei nº 12.527/2011 (LAI)**, na **LGPD (Art. 7º, § 3º — dados tornados manifestamente públicos pelo Poder Público)** e no **STF (RE 652.777)**. Solicitações de retificação podem ser abertas diretamente em `https://github.com/henriquemartiny-byte/Legislativo-Wrapped/issues/new`.

---

## 3. Política Editorial: 100% Informacional e Sem Juízo de Valor

Diferente de ferramentas que rotulam recibos como "atípicos", "anômalos" ou "fora da curva" — o que gera falsos positivos frequentes em rubricas heterogêneas (como aluguel mensal de escritório misturado com conta de internet, ou locação mensal de veículo misturada com alimentação) —, o **Legislativo Wrapped V2.2 adota postura estritamente descritiva e informacional**:

- **Zero classificação de anomalia/irregularidade:** nenhuma nota fiscal é marcada como suspeita, atípica ou fora do padrão.
- **Seção "Maiores Recibos do Ano":** lista os maiores pagamentos individuais de cada mandato ordenados puramente por valor nominal oficial, com fornecedor, CNPJ, data, rubrica e link direto para o documento na fonte primária.
- **Contexto descritivo (Mediana e Percentil 99):** no detalhe do recibo, exibimos apenas referências neutras da distribuição daquela rubrica na mesma Casa — a **mediana** ($M$) e o **percentil 99 (`P99`, Top 1%)** — acompanhadas de explicação explícita de que contratos mensais agrupados naturalmente possuem valor superior a compras avulsas.
- **Concentração de Fornecedor:** informa o percentual da cota destinado ao principal fornecedor do gabinete (dado aritmético puro).

### Enquadramento Regulamentar Separado por Casa
- **Câmara dos Deputados:** cita exclusivamente o **Ato da Mesa nº 43/2009** e alterações (CEAP), mapeado por rubrica exata (`COMBUSTÍVEIS`, `DIVULGAÇÃO`, `PASSAGENS`, `LOCAÇÃO DE VEÍCULOS`, `CONSULTORIAS`, etc.).
- **Senado Federal:** cita exclusivamente o **Ato da Comissão Diretora nº 3/2018** e alterações (CEAPS), respeitando o fato de que a rubrica `LOCOMOÇÃO, HOSPEDAGEM, ALIMENTAÇÃO, COMBUSTÍVEIS E LUBRIFICANTES` agrupa despesas distintas.

---

## 4. Classificação Legislativa (Estruturante vs. Simbólico)

A classificação de proposições (`PL`, `PEC`, `PLP`) usa heurística textual 100% determinística e auditável sobre a **ementa oficial**:
- **Simbólico / Homenagem:** ementas cujo objeto principal é instituição de data comemorativa (`"institui o dia nacional"`, `"dia de"`), concessão de título de `"capital nacional"`, denominação de logradouro/rodovia/obra pública (`"denomina"`, `"dá o nome"`), inscrição no Livro dos Heróis e Heroínas da Pátria ou concessão de título de patrono/honraria.
- **Estruturante / Substantivo:** demais `PLs`, `PECs` e `PLPs` (alteração de códigos, leis federais, orçamento, políticas públicas, tributação, direitos e regulação).

---

## 5. Checklist de Segurança Jurídica para Lançamento Independente

- [x] **Zero juízo de valor ou acusação:** nenhum termo como *"corrupto"*, *"desvio"*, *"farra"*, *"ilegal"*, *"atípica"* ou *"fora da curva"*. Apenas termos factuais e descritivos: *"total líquido reembolsado"*, *"maiores recibos individuais"*, *"principal fornecedor"* e *"percentil 99 da categoria"*.
- [x] **Link direto à fonte primária:** todo recibo e todo projeto de lei leva para a página oficial da Câmara ou do Senado onde o cidadão confere o documento original.
- [x] **Sem uso indevido de marca de terceiros:** removida qualquer referência a `"Spotify"` ou `"Spotify Design System"` da interface pública.
- [x] **Canal de Retificação visível:** modal de Metodologia informa como qualquer cidadão ou assessoria parlamentar pode reportar divergência de dados para reprocessamento imediato contra a fonte oficial.
- [x] **Aviso de atualização / 90 dias:** banner no topo deixa explícita a data de extração e o prazo regulamentar de prestação de contas.

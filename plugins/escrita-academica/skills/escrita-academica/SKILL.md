---
name: escrita-academica
description: >-
  Usar sempre que o utilizador peça para escrever, reescrever, rever, corrigir, resumir, expandir ou
  traduzir (PT/EN) texto para a universidade (Universidade de Leiria e Oeste, ESTG), ou para gerar um
  relatório Word ou uma apresentação PowerPoint, mesmo em pedidos curtos sem menção a universidade ou UC
  ("reescreve isto:", "corrige isto", "melhora este parágrafo", "rewrite this", "write the introduction"):
  relatórios, resumos/abstracts, introduções, conclusões, resumos alargados, artigos, propostas, capas e
  dissertações. Cobre a Licenciatura em Engenharia Mecânica (Estágio, PAF, Projeto Mecânico, Mecânica
  Aplicada, Automação Industrial, Órgãos de Máquinas I/II, DCM, Inglês) e o Mestrado em Engenharia da
  Conceção e Desenvolvimento do Produto / Product Design Engineering (UCs do 1.º ano, Estágio,
  Dissertação/Projeto), e admite cursos novos. Não se aplica a emails, mensagens, posts, código,
  documentação técnica de software nem mensagens de commit.
---

# Escrita Académica — Universidade de Leiria e Oeste (PT/EN, vários cursos)

Esta skill garante que qualquer texto universitário é escrito no registo real de cada tipo de relatório (não no estilo genérico de nenhuma IA), **em português ou em inglês com os mesmos maneirismos**, e que os documentos Word e PowerPoint partem sempre das templates institucionais atuais (Universidade de Leiria e Oeste, Escola de Tecnologia e Gestão).

**Regra de ativação por omissão:** qualquer pedido que envolva escrever, reescrever, rever, corrigir, resumir, expandir ou traduzir texto, ou gerar relatório/apresentação, carrega esta skill. Não perguntar se é trabalho académico: assume-se que é, porque um texto pessoal bem escrito no registo académico raramente prejudica, e uma pergunta a mais num pedido de duas linhas prejudica sempre. Só não carregar a skill quando já é obviamente outra coisa (email pessoal, mensagem informal, post de rede social, código, documentação de software, mensagem de commit).

Há dois tamanhos de pedido (Passo 0 decide qual) e, depois dos Passos 1 e 2, dois percursos: **escrever ou traduzir texto** (Passo 3, e Passo 5 se for pedido ficheiro) ou **rever um relatório existente** (Passo 4).

## Mapa de ficheiros

| Ficheiro | Para quê |
|---|---|
| `references/cursos.md` | Registo dos cursos, como reconhecer o curso, como **adicionar um curso novo** |
| `references/cursos/<curso>/curso.md` | Por curso: lista de UCs (slug, siglas), mapeamento UC → género, estado, templates, regras próprias |
| `references/cursos/<curso>/<lang>/ucs/<slug>.md` | Ficheiro de UC (onde existe): tarefas, terminologia, estrutura, ajustes, checklist |
| `references/shared/pt/guia-geral.md` · `references/shared/en/general-guide.md` | Regras gerais, IA a evitar, formatação institucional; o EN inclui a **tabela de transferência PT→EN** |
| `references/shared/pt/generos-base.md` · `references/shared/en/base-genres.md` | Seis géneros validados (G1 a G6), guardados uma só vez para todos os cursos; ler só os que o ficheiro da UC ou o `curso.md` indicar |
| `references/shared/prompt-conversao-gemini.md` | Prompt opcional para converter documentos pequenos em Markdown |
| `assets/templates/institucional/` | As quatro templates Word institucionais em vigor (estágio e dissertação/projeto, PT e EN) |
| `assets/templates/eng-mecanica/` | Templates próprias da licenciatura (DCM, OM1, Projeto Mecânico, duas apresentações), já com o logótipo da ULO |
| `assets/templates/mestrado-pde/` | Templates próprias de UC do mestrado (Design Sustentável em PT e EN; apresentação de Introdução à Investigação) |

## Plataforma de execução

As regras académicas (Passos 0 a 5) são as mesmas em qualquer plataforma. Esta secção define só a mecânica. Identificar a plataforma pelas ferramentas realmente disponíveis, não por suposição: um nome de ferramenta que não existe na sessão faz perder tempo ou falhar a entrega.

| Ação | Claude Code (terminal, app de desktop, IDE) | Claude.ai (web, app) | ChatGPT |
|---|---|---|---|
| Perguntas fechadas do Passo 0 | `AskUserQuestion` | `ask_user_input_v0`, quando disponível | mecanismo nativo de perguntas rápidas, se existir; senão texto corrido |
| Conversão de documentos pequenos | ler o ficheiro diretamente (`Read`) | sugerir Gemini + `references/shared/prompt-conversao-gemini.md` (poupa limites do Claude) | idem (opcional) |
| Documentos grandes / `.pdf` | ler com `Read` (páginas) ou seguir a skill `pdf` | enviar diretamente; seguir a skill de PDF disponível | enviar diretamente; ferramenta de leitura de ficheiros |
| Editar `.docx` / `.pptx` | seguir a skill `docx` / `pptx` | seguir a skill `docx` / `pptx` | ferramenta/canvas de edição de documentos |
| Área de trabalho | pasta da sessão (rascunhos no scratchpad, se existir) | `/home/claude/` | sandbox de ficheiros da sessão |
| Entrega do ficheiro final | guardar na pasta da sessão (ou onde o utilizador indicar) e, se existir, enviar com `SendUserFile` | guardar em `/mnt/user-data/outputs/` e usar `present_files` | download/anexo nativo |

Noutra plataforma: usar só ferramentas e caminhos efetivamente disponíveis, perguntar o mínimo e não presumir ferramentas exclusivas de Claude ou ChatGPT.

## Passo 0 — Pedido curto ou trabalho completo

**Pedido curto** (corrigir, reescrever, melhorar, encurtar ou traduzir um texto colado, até cerca de uma página, sem ficheiro pedido): **não fazer perguntas**. Manter a língua do texto (salvo pedido de tradução), deduzir o curso e a UC das pistas que existirem (`references/cursos.md`) e, sem pistas, usar G1 com `guia-geral.md` / `general-guide.md`. Ler os guias (Passo 2) e devolver o texto. Quem cola um parágrafo quer o parágrafo de volta, não um questionário; se o curso ou a UC mudarem algo importante, acrescentar no fim uma linha curta a dizer o que se assumiu.

**Trabalho completo** (relatório, capítulo, apresentação, ficheiro Word/PowerPoint, revisão de um relatório): fazer as perguntas abaixo, mas só as que ainda não têm resposta óbvia pelo que o utilizador já disse. Usar o mecanismo de perguntas da secção anterior para as fechadas, todas de uma vez; as outras podem ser em texto corrido.

1. **Curso e UC.** "De que curso e de que UC (ou Estágio, Projeto, Dissertação)?" Determina a pasta de curso e o ficheiro/linha de UC. Se só houver um curso plausível pelas pistas de `references/cursos.md`, não perguntar o curso.
2. **Língua de entrega: português ou inglês?** Regras: se o pedido é reescrever, corrigir ou rever um texto existente, manter a língua desse texto (salvo pedido de tradução); se o utilizador nomear a língua, usá-la; se o enunciado a fixar, usá-la; se o curso só admitir português (ver `curso.md`), usar português (na licenciatura, tudo é em português exceto a UC de **Inglês**, cujos trabalhos são sempre em inglês); caso contrário perguntar. A língua da conversa **não** decide a língua do documento. Não misturar línguas no mesmo documento, exceto Resumo em PT + Abstract em EN nos trabalhos em português.
3. **Documentos de contexto** (PDFs, áudios, notas, resumos). Pequenos (até ~2 páginas cada): sugerir converter com Gemini e colar o resultado. Grandes: pedir o envio direto.
4. **Enunciado** do trabalho: colar o texto; se longo, mesma lógica do ponto 3.
5. **Texto ou ficheiro:** "Queres o texto para colares tu, ou crio já o ficheiro Word?" Se for para **rever** um relatório existente, ir ao Passo 4.
6. **Só se pertinente:** trabalho em grupo (nomes e números na capa), requisitos do docente que substituam a template (nº de páginas, tipo de letra, formato curto tipo paper, dispensa de Resumo/Abstract), prazo, norma de citação exigida.

## Passo 1 — Identificar o curso e a UC

1. Curso: `references/cursos.md`. Pasta do curso: `references/cursos/<id>/`.
2. UC: consultar a lista do `curso.md` do curso. A UC pode ser dita em português, em inglês ou por sigla ("OM1", "PAF", "DCM", "PDE"...). Se não corresponder claramente a nenhuma, **perguntar**, não adivinhar (num pedido curto, usar G1 em vez de perguntar). A pergunta compensa porque UCs de nome parecido têm géneros e templates diferentes (OM1 e OM2, Estágio da licenciatura e do mestrado).
3. Se o pedido for de um curso ainda não registado, dizê-lo e usar G1 como base, ou propor acrescentar o curso (`references/cursos.md`, "Como adicionar um curso novo").

## Passo 2 — Ler os guias (sempre, antes de escrever)

Os guias descrevem os maneirismos de relatórios reais e aprovados; escritos de memória, os textos regressam ao estilo genérico de IA que esta skill existe para evitar.

Com a língua de entrega `L` (`pt` ou `en`) e o curso `C`, ler por esta ordem:

1. `references/shared/pt/guia-geral.md` (PT) ou `references/shared/en/general-guide.md` (EN);
2. o ficheiro da UC: `references/cursos/C/L/ucs/<slug>.md`, se existir. Indica os géneros a usar, a estrutura e os ajustes. Se não existir (licenciatura), a tabela UC → género do `curso.md` diz qual género usar. **UC sem género validado usa sempre G1 (Estágio)**. Na licenciatura, a UC de Inglês escreve-se em inglês, com `shared/en/` e G1;
3. as secções de `generos-base.md` / `base-genres.md` que o ficheiro da UC ou o `curso.md` nomear (só essas).

**Avisos ao utilizador — género e template são coisas diferentes:**
- **Género (registo da escrita):** a origem do género (validado, herdado ou G1 por omissão) **não se comunica**. Para o utilizador é só "o estilo da UC", e um aviso sobre isso só gera dúvidas sem lhe dar nada para fazer.
- **Template (ficheiro Word/PowerPoint):** quando não existe template própria da UC e se usa a de Estágio (ou outra adaptada), **avisar numa frase**, porque o utilizador pode ter uma template do docente que deva prevalecer.

**Regra geral (sempre):** registo impessoal por omissão. A 1.ª pessoa do plural só em Resumo/Abstract, Agradecimentos e, pontualmente, na Conclusão.

## Passo 3 — Escrever ou traduzir o texto

**Em português:** seguir rigorosamente o género (conectores preferidos, fórmulas fixas, tipo de marcadores, legendas, checklist) e o ficheiro da UC. Evitar a linguagem típica de IA (`guia-geral.md` §2).

**Em inglês:** o inglês é o **português validado, traduzido**, não inglês genérico. Decidir cada frase pelo padrão português (construção impessoal, conector, comprimento da frase, fórmula fixa) e só depois passá-la para inglês com a **tabela de transferência** de `references/shared/en/general-guide.md` §5. Inglês britânico. Manter as fórmulas fixas dos géneros (ex.: "This Network X defines...", "By comparing them, it is verified that...", "Due to..., ..."). Se o utilizador pedir para **traduzir** um texto que já esteja no registo PT, preservar a estrutura, a ordem das ideias, o comprimento das frases e as fórmulas, e converter só as palavras.

**Padrões de IA a evitar, em qualquer língua:** a lista completa está no §2 do guia geral (`guia-geral.md` / `general-guide.md`) e mantém-se só lá, para não haver duas versões a divergir. Antes de entregar, reler o texto contra essa lista; os deslizes mais frequentes são o travessão longo (—) a meio de frase, os conectores "além disso"/"furthermore" por defeito e a 1.ª pessoa do plural fora dos sítios onde é permitida. O docente reconhece estes padrões como escrita de IA, e é isso que penaliza o trabalho, mais do que qualquer erro técnico.

Aplica-se a qualquer output de texto, gere-se ou não um ficheiro a seguir.

## Passo 4 — Rever um relatório existente

Aplica-se quando o utilizador pede para **rever, corrigir, verificar ou dar feedback** sobre um relatório já escrito (`.docx`/`.pdf`), mesmo em formulações informais ("dá uma vista de olhos", "o que está mal aqui?"). Se for `.pdf`, extrair primeiro o conteúdo com a ferramenta da secção "Plataforma de execução". A revisão é feita **na língua do relatório** e nunca se limita ao conteúdo; cobre sempre três dimensões:

1. **Conteúdo:** completude, coerência, correspondência com o enunciado e com o ficheiro da UC, lacunas.
2. **Gramática e registo:** aplicar os guias da língua e o género da UC (conectores, construções impessoais, fórmulas fixas, IA a evitar). Em relatórios em inglês, assinalar também calques do português e inglês não britânico.
3. **Formatação e estrutura:** comparar com a template de referência (abaixo).

### Referência de formatação obrigatória

A **template de referência** é a institucional da mesma língua e do mesmo tipo de trabalho: relatório de estágio → `institucional/Modelo_relatorio_estagio_<PT|EN>.docx`; qualquer outro trabalho (dissertação, projeto, relatório de UC) → `institucional/Modelo_dissertacao_relatorio_projeto_<PT|EN>.docx`. Na licenciatura, a template da UC (ver `curso.md`) prevalece só nos elementos em que difira. **Se a UC tiver template própria** (ver `curso.md` e o ficheiro da UC, por exemplo Design Sustentável), essa é a referência de formatação e prevalece sobre a institucional.

1. Inspecionar a estrutura da template (no Claude, skill `docx`: `pandoc -t markdown` para leitura rápida, ou `unzip` + `document.xml` para estilos e numeração) para obter secções obrigatórias, ordem, estilos de título, numeração, legendas, cabeçalho/rodapé e capa.
2. Comparar secção a secção e assinalar: secções obrigatórias em falta (Originalidade e Direitos de Autor, Resumo/Abstract, Índice, listas, Bibliografia), secções fora de ordem ou com título divergente, desvios de formatação (numeração, legendas "Figura N.M - ...", cabeçalho, capa, numeração romana/árabe das páginas).
3. Qualquer parte estrutural em falta é complementada **copiando a secção da template** e adaptando o conteúdo, sem inventar estrutura nova.
4. **Precedência:** aplica-se a formatação da template de referência, **exceto** onde a template real usada pelo aluno ou o docente definir explicitamente outra para esse elemento; aí prevalece só nesse ponto. Não assumir formatação que não esteja confirmada.

### Como apresentar a revisão

- Organizar sempre nas três dimensões (Conteúdo / Gramática e registo / Formatação e estrutura), dizendo "sem problemas de formatação encontrados" em vez de omitir uma dimensão.
- Ser concreto: secção, frase ou página, e a correção sugerida.
- Se o utilizador quiser as correções no ficheiro, perguntar como as quer ver marcadas (alterações registadas, destaque a cores, ou substituição direta) e editar o documento existente com a skill `docx` sem o recriar a partir da template.

## Passo 5 — Gerar um ficheiro Word ou PowerPoint

Partir sempre de uma template de `assets/templates/`, nunca de um documento em branco: as templates já trazem o logótipo e o nome atuais da ULO, os estilos de título e de legenda, a numeração romana/árabe e os campos de Índice, e refazer isso à mão dá quase sempre um documento que o docente reconhece como fora do modelo. Copiar para a área de trabalho, editar mantendo formatação, cabeçalhos, numeração e estilos (no Claude, seguir a skill `docx` ou `pptx`), escrever o conteúdo no registo da UC (Passos 2 e 3) e entregar como definido em "Plataforma de execução".

### Qual template

| Tipo de trabalho | Português | English |
|---|---|---|
| Estágio (qualquer curso) | `institucional/Modelo_relatorio_estagio_PT.docx` | `institucional/Modelo_relatorio_estagio_EN.docx` |
| Dissertação ou Trabalho de Projeto (mestrado) | `institucional/Modelo_dissertacao_relatorio_projeto_PT.docx` | `institucional/Modelo_dissertacao_relatorio_projeto_EN.docx` |
| Relatório de UC do mestrado | a de dissertação/projeto, adaptada (abaixo) | a de dissertação/projeto, adaptada (abaixo) |
| UC do mestrado com template própria | a indicada no ficheiro da UC (`mestrado-pde/...`) | idem |
| Relatório de UC da licenciatura | a que o `curso.md` indicar (`eng-mecanica/...` ou fallback de Estágio) | fallback: `institucional/Modelo_relatorio_estagio_EN.docx` |
| Apresentação (PowerPoint) | a que o `curso.md` indicar; senão `eng-mecanica/Modelo_apresentacao_Estagio.pptx` adaptada, avisando que não é oficial | idem |

Estas são as únicas templates válidas: as anteriores (Politécnico de Leiria, logótipos IPL/ESTG) foram retiradas ou atualizadas, porque a instituição passou a chamar-se Universidade de Leiria e Oeste. Não repor nomes nem logótipos antigos, nem a partir de um relatório antigo que o utilizador envie como exemplo.

### Adaptar a template

Preencher, mantendo a formatação:

- **Antes de editar o XML:** os marcadores das templates (« Título », "Mestrado em XXXXX", "Nome do autor") vêm partidos em vários `<w:r>`; correr `scripts/merge_runs.py` da skill `docx` sobre o `document.xml` (e cabeçalhos) antes de procurar e substituir texto.
- **Capa e folha de rosto:** título; ciclo de estudos exatamente como indicado no `curso.md` do curso; nome do estudante; "Leiria, mês de ano". Nas templates de estágio, **apagar as linhas de TeSP e as de ciclos de estudos que não se aplicam**, ficando só a do curso. Orientação: docente orientador (e coorientador ou supervisor da entidade de acolhimento, no estágio).
- **Originalidade e Direitos de Autor:** completar o ciclo de estudos e o ano letivo; escolher "dissertação" ou "relatório de projeto" (e a concordância de género em português); usar sempre "Escola de Tecnologia e Gestão da Universidade de Leiria e Oeste".
- **Cabeçalhos:** substituir "Nome do autor" e o título do trabalho.
- **Elementos facultativos** (Dedicatória, Agradecimentos) e **quando aplicável** (Listas de Figuras, Tabelas, Siglas, Glossário, Anexos): preencher ou apagar por completo, sem deixar texto-guia da template. Todo o texto-guia (instruções a itálico ou entre "Inserir aqui...") tem de desaparecer.
- **Templates EN:** só têm Abstract (sem Resumo em português). Se o docente exigir Resumo, acrescentá-lo copiando a estrutura da template PT.
- **Relatório de UC** (usa a template de dissertação/projeto, ou a de estágio como fallback): trocar a frase de orientação da folha de rosto por "Trabalho realizado no âmbito da unidade curricular de [UC], lecionada por [docente]" (EN: "Work carried out within the scope of the curricular unit of [UC], taught by [lecturer]"); adaptar o texto de Originalidade ("relatório" em vez de "dissertação/relatório de projeto") e retirar a referência a provas públicas; manter Resumo e Abstract, salvo dispensa do docente. Se usar a de estágio, adaptar as secções específicas de estágio (Entidade de Acolhimento, Programa de Estágio) ao tipo de trabalho.
- **UC com template própria** (por exemplo, o resumo alargado de Design Sustentável com `mestrado-pde/SD_Template_PT.docx` ou `_EN.docx`): usar **só** essa template e as regras de formatação do ficheiro da UC; não juntar capa, Originalidade, Índice nem listas das templates institucionais. Substituir título, linha de autores (nomes separados por "&"), linha de emails, resumo, palavras-chave e secções, duplicando o parágrafo-modelo de cada estilo (títulos numerados com o estilo "Cabeçalho 1", legendas com o estilo Legenda e campo de numeração, referências com o estilo de referências); apagar todo o texto-guia e os exemplos. Em inglês, não copiar as gralhas da template EN (ver ficheiro da UC). Depois de gerar, converter para PDF e verificar o número de páginas face ao limite do enunciado.
- **Apresentação com template própria** (Introdução à Investigação, com `mestrado-pde/II_Proposal_template_2026_Final_LOGO_ULO.pptx`): seguir a skill `pptx`, manter os 5 diapositivos e o cabeçalho, substituir as caixas de texto-guia e o "TITLE" do cabeçalho de cada diapositivo.
- **Índice e listas:** após editar, atualizar os campos (marcar `w:updateFields` em `word/settings.xml` ou regenerar por LibreOffice) e, se não for possível, avisar o utilizador para atualizar os campos no Word (Ctrl+A, F9).
- Confirmar que as legendas usam o estilo "Legenda/caption" e a numeração por capítulo, e que o Resumo/Abstract começam em página ímpar.
- **Apresentações:** seguir a skill `pptx`; usar sempre as versões com o logótipo da ULO de `assets/templates/eng-mecanica/`.

Após gerar, converter para PDF e olhar para as páginas (skill `docx`) antes de entregar.

## Notas de manutenção

Quando o utilizador partilhar um relatório real de uma UC (ou quiser refinar um ficheiro):

1. Atualizar o ficheiro da UC (ou a linha da tabela do `curso.md`) com o género validado. Nos cursos com PT e EN, atualizar **as duas línguas**, mantendo-as espelhadas.
2. Se surgir um padrão novo que sirva mais do que uma UC, acrescentá-lo (ou criar um género G7) em `shared/pt/generos-base.md` **e** em `shared/en/base-genres.md`. Os géneros existem uma só vez: nunca os copiar para dentro de um curso.
3. Os guias não podem conter nomes de alunos, docentes, empresas ou títulos de trabalhos concretos, só padrões do género.
4. Dar prioridade a relatórios já revistos e aprovados (boa nota, ou indicados pelo utilizador como exemplo). Um relatório com erros conhecidos não dita padrões novos.
5. Para um curso novo, seguir "Como adicionar um curso novo" em `references/cursos.md`.

**Checklist de qualidade antes de dar uma UC como validada:** tem fórmulas fixas concretas (não só descrição genérica do registo)? Tem checklist próprio? Não repete o que já está em `guia-geral.md` ou `generos-base.md`? Foi validada a partir de um relatório real da UC, não de suposições? A versão inglesa reproduz os mesmos padrões da portuguesa?

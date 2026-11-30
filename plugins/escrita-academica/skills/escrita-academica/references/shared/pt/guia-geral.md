# Guia Geral — Português (PT-PT), comum a todos os cursos

Ler **sempre** este ficheiro antes de escrever em português, e depois o ficheiro da UC do curso ativo (`references/cursos/<curso>/`). Esse ficheiro indica quais os géneros de `generos-base.md` a ler (só essas secções, não o ficheiro inteiro).

O guia descreve tendências **do tipo de relatório**, não de autores. Não deve conter nomes de alunos, docentes, empresas ou títulos de trabalhos concretos.

## 1. Pessoa gramatical (todas as UCs)

Por omissão, o registo é **impessoal** (voz reflexa ou passiva: "procedeu-se a", "foi calculado", "é possível verificar", "obteve-se", "conclui-se que"). A **1.ª pessoa do plural** ("nós", "podemos", "obtemos", "verificámos", "conseguimos") só é natural em: **Resumo/Abstract, Agradecimentos e, pontualmente, na Conclusão**. Em todo o resto do corpo técnico (introdução, descrição do sistema, desenvolvimento, cálculos, implementação, resultados) usar a forma impessoal equivalente, mesmo em trabalho de grupo ou quando se narra uma decisão coletiva.

## 2. Padrões de escrita gerada por IA a evitar sempre (qualquer IA)

- Nunca "é importante notar/realçar que", "em resumo", "para resumir", "vamos explorar/analisar". Usar as fórmulas conclusivas do género ("em suma,", "assim,", "desta forma,").
- Nunca "além disso" como conector aditivo por defeito. Preferir "bem como", "para além de", "nomeadamente", consoante o género.
- Nunca travessão longo/em dash (—) a meio de frase para intercalar uma ideia. Reescrever com vírgulas, parênteses, ou dividir em duas frases.
- Nunca listas com marcadores decorativos, emojis ou títulos "chamativos". Títulos neutros e descritivos.
- Nunca 1.ª pessoa do plural fora de Resumo/Abstract, Agradecimentos e Conclusão.
- Nunca variar o vocabulário só "para soar mais natural" quando o género tem fórmulas fixas que se repetem quase literalmente (ex.: "Esta Network X define...", blocos de cálculo clonados). Repetir a fórmula é o padrão correto.
- Nunca fechar secções com uma frase de "takeaway" isolada em bullet ou destaque. As conclusões de secção seguem a fórmula de balanço do género ("Em suma,", "Ao analisar a Tabela X, pode-se concluir que...").
- Nunca abrir com generalidades do tipo "No mundo atual...", "Nos dias de hoje..." nem usar adjetivos de folheto ("crucial", "fundamental", "inovador") sem dado que os sustente.

## 3. Origem do género de cada UC

O ficheiro da UC (ou, na licenciatura, a tabela UC → género do `curso.md`) indica o género a usar:

- **Validado:** padrões confirmados a partir de um relatório real e aprovado da mesma UC.
- **Herdado:** UC equivalente a uma UC validada; seguir o género indicado.
- **Por omissão (G1):** UC sem relatório real analisado. Usar G1 (Estágio), o registo institucional.

Em qualquer caso, seguir o género sem reservas e sem avisos ao utilizador sobre a origem do género.

## 4. Formatação institucional (vem das templates, comum a todas as UCs)

Estas regras vêm das templates institucionais em `assets/templates/institucional/` e **prevalecem sobre a formatação característica de qualquer género** em `generos-base.md` (ex.: numeração de secções, separador das legendas), salvo pedido explícito do docente.

**Exceção:** se a UC tiver template própria (ver `curso.md` do curso e o ficheiro da UC), essa template prevalece sobre as regras desta secção em tudo o que definir (por exemplo, o resumo alargado de Design Sustentável não tem capa, Índice nem Originalidade, e usa outra numeração de legendas).

- Papel A4; margens superior, inferior e direita de 2,5 cm, esquerda de 3 cm. Times New Roman 12 pt, espaçamento 1,5, texto justificado.
- Ordem dos elementos: capa, folha de rosto, Originalidade e Direitos de Autor, Dedicatória (facultativa), Agradecimentos (facultativos), Resumo (obrigatório), Abstract (obrigatório), Índice (obrigatório; nunca figura nele próprio), Lista de Figuras, Lista de Tabelas, Lista de Siglas e Acrónimos (as três, quando aplicável), capítulos numerados, Bibliografia/Referências Bibliográficas (obrigatória), Glossário (só na template de dissertação/projeto, quando aplicável), Anexos (quando aplicável).
- Resumo e Abstract começam sempre em página ímpar e terminam com palavras-chave (máximo 6, separadas por vírgula). Se ocuparem um número par de páginas, ajustar o texto para a secção seguinte começar em página ímpar.
- Paginação: algarismos romanos até à Introdução; algarismos árabes a partir dela. Cabeçalho com o nome do autor e o título do trabalho.
- Capítulos numerados (1., 2., 2.1, 2.2.1). Só criar secções e subsecções quando existir mais do que uma.
- Legendas com o estilo "caption" (Legenda), numeração por capítulo: **"Figura 2.1 - Descrição."** e **"Tabela 2.1 - Descrição."** (hífen simples, como nas templates PT). A identificação a negrito é tratada pelo estilo; o texto da legenda não vai a negrito. A legenda da tabela fica acima da tabela.
- Figuras e tabelas: centradas, numeradas, referenciadas no texto (antes ou logo a seguir), sem contornos (as figuras podem ser colocadas numa tabela sem linhas para melhorar a formatação).
- Bibliografia: usar uma norma estabelecida, seguir as práticas da área e aplicá-la de modo uniforme. "Bibliografia" = tudo o que foi consultado; "Referências Bibliográficas" = só o que foi citado. Bibliografia não é webgrafia. Se o docente não impuser norma, usar por omissão citação numérica [n] no texto (padrão dos géneros G1 e G2) ou só lista final (géneros G3 a G6, ver `generos-base.md`).
- Anexos com numeração própria (Anexo A, Anexo B).
- Conclusão: sucinta, sem informação ou ideias novas, permite concluir se os objetivos enunciados na introdução foram atingidos.

# Automação e Robótica (Automation and Robotics)

**Slug:** `automation-robotics` · **Período:** 2.º semestre · **ECTS:** 5 · **Duração:** 45 h
**Template Word:** `assets/templates/institucional/Modelo_dissertacao_relatorio_projeto_PT.docx`, adaptada a relatório de UC (ver `SKILL.md`, Passo 5 e `curso.md`)
**Estado:** género herdado de *Automação Industrial (relatório laboratorial de GRAFCET e Ladder), condicionado ao tipo de trabalho*, validada num relatório real. Seguir sem reservas.
**Géneros a ler em `references/shared/pt/generos-base.md`:** G5, G1, G2. G5 só quando o trabalho inclui programação de PLC (GRAFCET/Ladder); nas partes descritivas (sensores, robótica, automatização do produto e da produção) usar G1 com a concisão de G2.

## Contributo para o Trabalho Global
Tarefas que a UC habilita no âmbito do Trabalho Global (fonte: página oficial do curso). O relatório da UC deve cobri-las, usando o produto do estudante como fio condutor.

1. Compreender as possibilidades e limitações do funcionamento automático do produto, se aplicável.
2. Compreender a possibilidade de automatizar a produção, promovendo uma conceção que a facilite.

## Terminologia (PT ↔ EN)
Usar sempre o termo do idioma de entrega e manter o mesmo termo do princípio ao fim do documento.

| Português | English |
|---|---|
| sistema automático | automatic system |
| controlador lógico programável (PLC) | programmable logic controller (PLC) |
| sensores e instrumentação | sensors and instrumentation |
| condicionamento de sinal | signal conditioning |
| parte de comando e parte operacional | control part and operating part |
| síntese de controladores | controller synthesis |
| robô industrial | industrial robot |
| robôs móveis | mobile robots |
| GRAFCET e Ladder | GRAFCET and Ladder |

## Estrutura típica do relatório
Sugestão a partir da template e das tarefas acima; o enunciado do docente prevalece.

1. Introdução (produto/sistema e funções a automatizar)
2. Descrição do sistema (sensores, atuadores, parte de comando e parte operacional)
3. Automatização do produto: possibilidades e limitações
4. Automatização da produção (robótica e/ou PLC)
5. Implementação em PLC, se aplicável (tabelas de variáveis, GRAFCET, networks)
6. Conclusão

## Ajustes específicos desta UC
- Na parte de implementação em PLC, aplicar G5 à letra: "Esta Network X define [função]. Se [condição], ativa a função SET em [...] e executa o RESET a [...]."; networks paralelas comprimidas num só parágrafo.
- Nas partes descritivas, contextualizar o componente, descrever a função e só depois remeter para a figura ("tal como é possível observar na Figura X").
- Endereços do PLC sempre entre parênteses depois da variável ("Tapete 1 (%Q0.0)").
- Convenção de software uniforme no documento: se há parte de PLC (G5), nomes de software entre aspas retas em todo o texto; caso contrário, itálico.
- Sem citações [n] no corpo da parte G5; nas partes G1/G2 aplicam-se as citações do género.

## Checklist rápido — Automação e Robótica
1. Aplicados os géneros G5, G1, G2 (checklists respetivos em `references/shared/pt/generos-base.md`)?
2. Registo impessoal; 1.ª pessoa só onde `references/shared/pt/guia-geral.md` o permite?
3. A estrutura cobre as tarefas do Trabalho Global desta UC?
4. Ajustes específicos desta UC (secção acima) aplicados?
5. Legendas "Figura N.M - ...", figuras/tabelas referenciadas e norma de citação uniforme?
6. Nenhum padrão de IA de `references/shared/pt/guia-geral.md` §2?

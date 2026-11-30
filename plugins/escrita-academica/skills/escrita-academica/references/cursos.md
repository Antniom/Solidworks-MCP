# Registo de cursos

Cada curso vive numa pasta própria em `references/cursos/<id>/`, com um `curso.md` (lista de UCs, mapeamento UC → género, templates, regras próprias). Tudo o que é comum aos cursos (géneros validados, regras gerais, IA a evitar, formatação institucional) está em `references/shared/`, guardado **uma só vez**.

| ID | Curso | Línguas | Pasta | Ficheiros de UC |
|---|---|---|---|---|
| `eng-mecanica` | Licenciatura em Engenharia Mecânica (ESTG, Universidade de Leiria e Oeste) | PT (EN só na UC de Inglês) | `references/cursos/eng-mecanica/` | `pt/ucs/estagio.md`; as restantes UCs seguem a tabela de `curso.md` |
| `mestrado-pde` | Mestrado em Engenharia da Conceção e Desenvolvimento do Produto (Product Design Engineering) | PT e EN | `references/cursos/mestrado-pde/` | `pt/ucs/<slug>.md` e `en/ucs/<slug>.md` (14 UCs) |

## Como reconhecer o curso a partir do pedido

- Menciona UCs como Órgãos de Máquinas, PAF, DCM, Projeto Mecânico, Mecânica Aplicada, Automação Industrial, "licenciatura", "Eng. Mecânica": `eng-mecanica`.
- Menciona Design do Produto, Design Sustentável, Materiais de Alto Desempenho, Prototipagem, Reciclagem, Trabalho Global, "mestrado", "PDE", "Product Design Engineering", ou o pedido está em inglês para trabalho do mestrado: `mestrado-pde`.
- Se houver dúvida (por exemplo, "Estágio", "Automação" ou "Dissertação" a seco), **perguntar o curso**. Uma UC com o mesmo nome pode existir nos dois cursos com géneros diferentes.

## Como adicionar um curso novo

1. Copiar `references/cursos/_modelo/` para `references/cursos/<id-novo>/` e preencher `curso.md` (nome oficial, línguas, lista de UCs com slug, mapeamento UC → género, templates, regras próprias).
2. Para cada UC com relatório real analisado, criar `pt/ucs/<slug>.md` (e `en/ucs/<slug>.md` se o curso admitir inglês) a partir de `_modelo/uc.md`. Para UCs ainda sem relatório real, apontar para G1 (género por omissão).
3. **Não duplicar género nenhum.** Se um relatório novo trouxer um padrão que não cabe em G1 a G6, acrescentar um género novo (G7...) em `shared/pt/generos-base.md` **e** em `shared/en/base-genres.md`, e só depois referenciá-lo nos ficheiros de UC.
4. Templates específicas do curso vão para `assets/templates/<id-novo>/`; as institucionais mantêm-se em `assets/templates/institucional/`.
5. Acrescentar uma linha à tabela acima e, se necessário, uma linha às pistas de reconhecimento.
6. Atualizar a `description` do `SKILL.md` só se o curso trouxer termos novos que devam disparar a skill.

# Prompt para converter documentos de contexto em Markdown (via Gemini) / Prompt to convert context documents into Markdown (via Gemini)

Usar quando o utilizador tiver documentos de contexto **pequenos** (até cerca de 2 páginas cada: PDFs, notas, resumos, transcrições de áudio, enunciados curtos) e quiser poupar os limites de utilização do Claude, convertendo-os primeiro no Gemini e colando aqui só o resultado.

**Sugerir** para documentos curtos (até ~2 páginas ou poucos minutos de áudio). **Não sugerir** para documentos longos (+2 páginas), PDFs extensos, áudios longos ou vários ficheiros grandes: pedir o envio direto, que o Claude e o ChatGPT lidam melhor com estes do que com uma conversão prévia.

Use when the user has **small** context documents (up to about 2 pages each) and wants to save usage limits by converting them in Gemini first. **Do not suggest** it for long documents: ask for a direct upload instead.

---

## Prompt em português (copiar e enviar ao utilizador)

```
Converte o(s) documento(s) em anexo (podem ser PDFs, áudios, notas manuscritas digitalizadas, resumos ou transcrições) para um único ficheiro em formato Markdown (.md), limpo e bem estruturado.

Regras:
- Preserva os títulos e a hierarquia de secções originais (usa #, ##, ### consoante o nível).
- Preserva listas, tabelas, valores numéricos, fórmulas e unidades exatamente como aparecem no original. Não arredondes nem "corrijas" números.
- Se houver figuras, gráficos ou imagens, não as reproduzas: descreve brevemente o que mostram entre parênteses (ex.: "(Figura 3: gráfico de tensão vs. deformação)").
- Remove apenas ruído irrelevante: cabeçalhos e rodapés repetidos, números de página, marcas de água.
- Não resumas nem interpretes o conteúdo. Transcreve e converte fielmente, sem adicionar opiniões ou explicações tuas.
- Se for um áudio, transcreve primeiro e depois organiza em Markdown como acima.
- Mantém o documento na língua original; não traduzas.

No final, dá-me o resultado pronto a copiar, dentro de um bloco de código markdown.
```

## Prompt in English (copy and send to the user)

```
Convert the attached document(s) (PDFs, audio, scanned handwritten notes, summaries or transcripts) into a single clean, well-structured Markdown (.md) file.

Rules:
- Preserve the original headings and section hierarchy (use #, ##, ### according to the level).
- Preserve lists, tables, numerical values, formulas and units exactly as in the original. Do not round or "correct" numbers.
- If there are figures, charts or images, do not reproduce them: briefly describe what they show in brackets (e.g. "(Figure 3: stress vs. strain graph)").
- Remove only irrelevant noise: repeated headers and footers, page numbers, watermarks.
- Do not summarise or interpret the content. Transcribe and convert faithfully, without adding opinions or explanations of your own.
- If it is audio, transcribe first and then organise it in Markdown as above.
- Keep the document in its original language; do not translate.

At the end, give me the result ready to copy, inside a markdown code block.
```

Depois de o utilizador colar aqui o resultado, usá-lo como contexto para os Passos 2 e 3 da skill.

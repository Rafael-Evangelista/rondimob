- source_spec: `/workspace/_bmad-output/implementation-artifacts/spec-1-2-criar-conta-de-corretor-ou-de-imobiliaria.md`
  summary: The signup view's IntegrityError handler for a duplicate email is not covered by a test.
  evidence: clean_email already rejects an email that exists, so the sequential test passes if the except block is removed. Only an insert that races past that check reaches the handler.

- source_spec: `C:\Projetos\Pessoal\rondimob\_bmad-output\implementation-artifacts\spec-paginar-anuncios-encontrados.md`
  summary: Load only the current page of stored listings instead of the whole account history.
  evidence: resultados_gravados already materializes every RadarVisto before the pager slices 12 rows. Changing that means filtering in the database, which is a separate change from the page controls.

# UMLS → PrimeKG mapping (local only)

`umls_to_mondo_mapping.json` is **not included** in this repository.

## Why

The rare-disease scanner maps UMLS CUIs returned by the ZebraMap FAISS index
to PrimeKG disease IDs. That mapping is derived from UMLS / ZebraMap metadata.
The UMLS Metathesaurus license prohibits redistributing the Metathesaurus or
subsets of it, including individual vocabulary sources, except under specific
conditions (see the [UMLS license agreement](https://uts.nlm.nih.gov/uts/assets/LicenseAgreement.pdf),
especially §3 and §12). A standalone CUI→ID table is exactly the kind of
UMLS-derived subset that should not be published in a public repository.

## What to do instead

If you have a UMLS license and a licensed ZebraMap copy:

1. Obtain the ZebraMap metadata that links UMLS CUIs to disease names.
2. Resolve those names against `data/mondo/kg_disease_to_id.json` (or your
   local PrimeKG index).
3. Write the result to:

   ```text
   data/mappings/umls_to_mondo_mapping.json
   ```

   as a flat JSON object:

   ```json
   {
     "C0023443": "18935",
     "C0162359": "10585"
   }
   ```

4. Keep the file local. It is ignored by `.gitignore`.

If the file is absent, the rare-disease scanner still loads the FAISS index but
cannot map retrieved CUIs to PrimeKG/MONDO IDs, so `/score_rare` will not
produce symbolic scores. Every non-rare command is unaffected.

## Attribution

If you use UMLS content locally, cite the UMLS and comply with your license.
If you use ZebraMap, cite:

> Islam, M.S.; Jamal, A.; Alkhathlan, A. ZebraMap: A Multimodal Rare Disease
> Knowledge Map with Automated Data Aggregation & LLM-Enriched Information
> Extraction Pipeline. *Diagnostics* 2026, 16, 107.
> <https://doi.org/10.3390/diagnostics16010107>

# freeapps

The Arabic and English app catalogs (`IPA-AR.json` and `IPA-EN.json`) are updated on `main` by the GitHub Actions sync workflow.

Production: https://ikiraplus.pages.dev/

## Deployment verification

After a catalog sync, verify the **Cloudflare Pages** check for the latest commit has completed successfully. A successful GitHub Actions sync does not mean Cloudflare has published the same commit yet.

If https://ikiraplus.pages.dev/IPA-AR.json does not match `IPA-AR.json` on `main`, inspect or retry the deployment from the Cloudflare Pages dashboard. Avoid editing or truncating the catalog to address a deployment delay.

## Specialized English translation (iOS / sideloading)

`domain_translation.py` uses a reviewed translation memory derived from the
catalog descriptions, then protects technical terminology before translating
unfamiliar text with the existing Google and MyMemory providers. No new paid API
or key is required. Translation memory is deterministic, not model fine-tuning.

- `ios-translation-memory.tsv`: exact feature lines and their reviewed English
  equivalents; normalized spelling, punctuation and list formatting are handled
  in code.
- `ios-translation-glossary.tsv`: technical phrases for iOS, signing, tweaks,
  messaging and games. Add longer, unambiguous phrases rather than generic words.
- `translation-overrides.json`: app-specific, exact-source reviewed descriptions
  (highest priority). Never reuse an override for changed Arabic text.

Existing English descriptions are upgraded locally when there is a confident
line match, without retranslating the whole catalog or invalidating its cache.
Unknown descriptions still use the existing rate-limited providers. The
original Arabic source, metadata, and emulator credit are preserved.

Run the offline regression suite from the repository root:

```sh
python -m unittest discover -s tests -v
```

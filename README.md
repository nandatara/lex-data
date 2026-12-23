# lex-data

Data for **Lexicon**, the bilingual dictionaries English ↔ French, German, Spanish and Russian
(app: [lex-web](https://github.com/nandatara/lex-web)).

Source: the English [Wiktionary](https://en.wiktionary.org/), extracted by [Wiktextract](https://github.com/tatuylonen/wiktextract)
(T. Ylonen, *Wiktextract: Wiktionary as Machine-Readable Structured Data*, LREC 2022), downloaded from
[kaikki.org](https://kaikki.org/dictionary/rawdata.html). Wiktionary's content is licensed under CC BY-SA 3.0
and the GFDL, and so is this data.

## Building

1. Download `raw-wiktextract-data.jsonl.gz` (about 2.9 GB) from https://kaikki.org/dictionary/rawdata.html
   into `../raw/` (outside this repository).
2. Optional, about three times faster: `pip install orjson`
3. From the root of this repository:

   ```
   python tools/build_lex.py ../raw/raw-wiktextract-data.jsonl.gz
   ```

The file is read once, compressed as it is, and `v1/` is written. Rerun it whenever you download a newer
file (kaikki.org updates it every few days; once or twice a year is plenty).

| Path | Contents |
|---|---|
| `v1/catalog.json` | languages, counts, build date, source and licence |
| `v1/L/index.json`, `index-N.json` | headwords of language L (fr, de, es, ru) → entry ids, in shards of about 100 kB |
| `v1/L/text/N.json` | the entries in chunks of about 150 kB: part of speech, head line, IPA, a recording, senses with tags, examples with their English translation, synonyms, derived terms, etymology, the inflection table |
| `v1/L/forms.json`, `forms-N.json` | inflected forms → lemma and description (*allions* → *aller*, 1st pl. imperfect indicative) |
| `v1/en-L/index.json`, `index-N.json` | English → L: Wiktionary's translation tables, then English equivalents taken from the glosses of the L entries |

Options: `--langs=fr,de` builds only those languages; `--keep` keeps `build/tmp` (the filtered extract, a few
GB) so that `python tools/build_lex.py --from-tmp` can rebuild `v1/` without reading the big file again.

`tools/sample_wiktextract.py` takes a small sample of the big file, for developing the converter.

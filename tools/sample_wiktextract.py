"""Take a small sample of the Wiktextract data for the bilingual dictionaries.

Download raw-wiktextract-data.jsonl.gz (about 2.9 GB) from https://kaikki.org/dictionary/rawdata.html, then run

    python sample_wiktextract.py raw-wiktextract-data.jsonl.gz

It reads the file as it is (no need to unpack it) and writes wiktextract-sample.jsonl: the first 1,500 entries
for each of English, French, German, Spanish and Russian, plus a few well-known words in full. That is a few
megabytes; send it back so the converter can be written against the real data. Reading the whole file takes
about 10 to 20 minutes; it stops early once every sample is full.
"""
import gzip, json, sys

LANGS = {'en', 'fr', 'de', 'es', 'ru'}
PER_LANG = 1500
# a few words whose entries are long and varied (irregular verbs, many senses), kept wherever they appear
WANTED = {
    'en': {'go', 'be', 'set', 'run', 'water', 'house', 'mouse', 'child'},
    'fr': {'aller', 'être', 'avoir', 'faire', 'eau', 'maison', 'œil', 'cheval'},
    'de': {'gehen', 'sein', 'haben', 'Haus', 'Wasser', 'Mann', 'Mutter', 'gut'},
    'es': {'ir', 'ser', 'estar', 'tener', 'agua', 'casa', 'hacer', 'bueno'},
    'ru': {'идти', 'быть', 'видеть', 'дом', 'вода', 'человек', 'хороший', 'мать'},
}


def main(path, out='wiktextract-sample.jsonl'):
    count = {l: 0 for l in LANGS}
    wanted_left = sum(len(v) for v in WANTED.values())
    seen_wanted = set()
    n = 0
    with gzip.open(path, 'rt', encoding='utf-8') if path.endswith('.gz') else open(path, encoding='utf-8') as f, \
            open(out, 'w', encoding='utf-8') as w:
        for line in f:
            n += 1
            if n % 500000 == 0:
                print(f'{n:,} lines read; sample so far: {count}', flush=True)
            # cheap test before parsing: the language code appears near the start of each line
            head = line[:400]
            if not any(f'"lang_code": "{l}"' in head or f'"lang_code":"{l}"' in head for l in LANGS):
                if '"lang_code"' in head:
                    continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            l, word = o.get('lang_code'), o.get('word')
            if l not in LANGS:
                continue
            keep = False
            if count[l] < PER_LANG:
                count[l] += 1; keep = True
            if word in WANTED[l]:
                keep = True
                if (l, word) not in seen_wanted:
                    seen_wanted.add((l, word)); wanted_left -= 1
            if keep:
                w.write(line if line.endswith('\n') else line + '\n')
            if wanted_left <= 0 and all(c >= PER_LANG for c in count.values()):
                break
    print(f'Done after {n:,} lines: {count}; {len(seen_wanted)} of the chosen words found. Wrote {out}.')


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1])

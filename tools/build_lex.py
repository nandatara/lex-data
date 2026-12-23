"""Build the bilingual dictionaries English ↔ French, German, Spanish, Russian from Wiktextract data.

Source: raw-wiktextract-data.jsonl.gz from https://kaikki.org/dictionary/rawdata.html (the English Wiktionary,
extracted by Wiktextract; Wiktionary's licence: CC BY-SA 3.0 and GFDL). Run from the root of lex-data:

    python tools/build_lex.py ../raw/raw-wiktextract-data.jsonl.gz

The file is read once, compressed as it is (24.8 GB unpacked; about 30-60 minutes, faster with `pip install
orjson`), and v1/ is written:

  v1/catalog.json            languages, counts, date, source
  v1/L/index.json, index-N   headwords of language L (fr de es ru) → entry ids, in shards of about 100 kB
  v1/L/text/N.json           the entries, in chunks of about 150 kB: part of speech, head line, pronunciation,
                             senses with tags and examples (with English translations), etymology, synonyms,
                             the inflection table
  v1/L/forms.json, forms-N   inflected forms → lemma and description (allions → aller, 1st pl. imperfect)
  v1/en-L/index.json, -N     English → L: Wiktionary's translation tables, then English words taken from the
                             glosses of the L entries

Options: --langs fr,de (only these), --keep (keep build/tmp, the filtered extract, to rebuild without reading
the big file again: python tools/build_lex.py --from-tmp).
"""
import gzip, json, os, re, sys, time, unicodedata, shutil
try:
    import orjson
    loads = orjson.loads
except ImportError:
    loads = json.loads

LANGS = ['fr', 'de', 'es', 'ru']
NAMES = {'en': 'English', 'fr': 'French', 'de': 'German', 'es': 'Spanish', 'ru': 'Russian'}
NATIVE = {'en': 'English', 'fr': 'Français', 'de': 'Deutsch', 'es': 'Español', 'ru': 'Русский'}
OUT, TMP = 'v1', 'build/tmp'
INDEX_SHARD, TEXT_CHUNK = 100_000, 150_000


def dump(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, separators=(',', ':'))


# ------------------------------------------------------------------ keys
FOLD = {'ß': 'ss', 'œ': 'oe', 'æ': 'ae', 'ø': 'o', 'ł': 'l', 'đ': 'd', 'ı': 'i'}
def fold(s):
    """the search key: lower case, accents, stress marks and ё folded (été → ete, идти́ → идти, ёж → еж)"""
    s = unicodedata.normalize('NFD', s.lower())
    s = ''.join(c for c in s if unicodedata.category(c) != 'Mn')
    s = ''.join(FOLD.get(c, c) for c in s)
    return re.sub(r'[\s\-‐’\'.]+', ' ', s).strip()


# ------------------------------------------------------------------ labels for inflected forms
ABBR = {'first-person': '1st', 'second-person': '2nd', 'third-person': '3rd', 'singular': 'sg.', 'plural': 'pl.', 'dual': 'du.',
        'masculine': 'm.', 'feminine': 'f.', 'neuter': 'n.', 'animate': 'anim.', 'inanimate': 'inan.',
        'nominative': 'nom.', 'accusative': 'acc.', 'genitive': 'gen.', 'dative': 'dat.', 'instrumental': 'ins.',
        'prepositional': 'prep.', 'locative': 'loc.', 'vocative': 'voc.', 'partitive': 'part.',
        'indicative': 'indicative', 'subjunctive': 'subjunctive', 'imperative': 'imperative', 'conditional': 'conditional',
        'participle': 'participle', 'infinitive': 'infinitive', 'gerund': 'gerund',
        'comparative': 'comparative', 'superlative': 'superlative', 'diminutive': 'diminutive', 'augmentative': 'augmentative',
        'strong': 'strong', 'weak': 'weak', 'mixed': 'mixed', 'definite': 'def.', 'indefinite': 'indef.',
        'short-form': 'short form', 'perfective': 'pf.', 'imperfective': 'impf.', 'formal': 'formal', 'informal': 'informal'}
ORDER = ['first-person', 'second-person', 'third-person', 'singular', 'dual', 'plural', 'masculine', 'feminine', 'neuter',
         'animate', 'inanimate', 'nominative', 'accusative', 'genitive', 'dative', 'instrumental', 'prepositional', 'locative',
         'vocative', 'partitive', 'strong', 'weak', 'mixed', 'definite', 'indefinite', 'short-form']
TENSES = {'present', 'past', 'preterite', 'imperfect', 'future', 'perfect', 'pluperfect', 'aorist', 'future-perfect', 'past-anterior'}
MOODS = {'indicative', 'subjunctive', 'imperative', 'conditional', 'optative'}
SKIP_TAGS = {'form-of', 'inflection-template', 'table-tags', 'class', 'romanization', 'canonical', 'multiword-construction',
             'error-unrecognized-form', 'includes-article', 'auxiliary'}


def label(tags):
    tags = [t for t in tags if t not in SKIP_TAGS]
    first = [t for t in ORDER if t in tags]
    rest = [t for t in tags if t not in first]
    rest.sort(key=lambda t: 0 if t in TENSES else 1 if t in MOODS else 2)      # present indicative, not indicative present
    return ' '.join([ABBR.get(t, t) for t in first] + [ABBR.get(t, t.replace('-', ' ')) for t in rest])


# ------------------------------------------------------------------ pass 1: the big file → build/tmp
def top_lang(line):
    """the entry's own lang_code is the last one on the line (the ones inside translations come before it)"""
    i = line.rfind('"lang_code"')
    if i < 0: return None
    m = re.match(r'"lang_code":\s*"([^"]*)"', line[i:i + 40])
    return m.group(1) if m else None


def compact(o):
    """one entry, as stored: only what the app shows. Senses that only say 'inflection of X' become forms instead."""
    senses, formof = [], []
    for s in o.get('senses', []):
        gl = s.get('glosses') or s.get('raw_glosses') or []
        tags = [t for t in s.get('tags', []) if t not in SKIP_TAGS]
        if s.get('form_of') or 'form-of' in s.get('tags', []):
            for f in s.get('form_of', []):
                if f.get('word'): formof.append((f['word'], label(s.get('tags', []))))
            continue
        if not gl: continue
        sense = {'g': gl}
        if tags: sense['t'] = tags
        if s.get('qualifier'): sense['q'] = s['qualifier']
        ex = []
        for x in s.get('examples', [])[:2]:
            t = x.get('text')
            if t and len(t) < 400: ex.append([t, x.get('english') or x.get('translation') or ''])
        if ex: sense['x'] = ex
        syn = [y['word'] for y in s.get('synonyms', [])[:8] if y.get('word')]
        if syn: sense['sy'] = syn
        senses.append(sense)
    forms = []
    for f in o.get('forms', []):
        w, tags = f.get('form', ''), f.get('tags', [])
        if not w or w == '-' or set(tags) & {'table-tags', 'inflection-template', 'class', 'romanization'}: continue
        forms.append([w, label(tags)])
    e = {'w': o['word'], 'p': o.get('pos', '')}
    ht = (o.get('head_templates') or [{}])[0].get('expansion')
    if ht and ht != o['word']: e['h'] = ht
    ipa = next((x['ipa'] for x in o.get('sounds', []) if x.get('ipa')), None)
    if ipa: e['ipa'] = ipa
    au = next((x['mp3_url'] for x in o.get('sounds', []) if x.get('mp3_url')), None)
    if au: e['au'] = au
    if senses: e['s'] = senses
    et = o.get('etymology_text')
    if et: e['et'] = et if len(et) < 700 else et[:700].rsplit(' ', 1)[0] + ' …'
    if forms: e['f'] = forms[:240]
    syn = [y['word'] for y in o.get('synonyms', [])[:12] if y.get('word')]
    if syn: e['sy'] = syn
    der = [y['word'] for y in o.get('derived', [])[:30] if y.get('word')]
    if der: e['d'] = der
    return e, formof


def pass1(src, langs):
    os.makedirs(TMP, exist_ok=True)
    out = {l: open(f'{TMP}/{l}.jsonl', 'w', encoding='utf-8') for l in langs}
    fout = {l: open(f'{TMP}/{l}-forms.jsonl', 'w', encoding='utf-8') for l in langs}
    tr = open(f'{TMP}/en-trans.jsonl', 'w', encoding='utf-8')
    want = set(langs)
    t0, n, kept = time.time(), 0, {l: 0 for l in langs + ['en']}
    opener = gzip.open(src, 'rt', encoding='utf-8') if src.endswith('.gz') else open(src, encoding='utf-8')
    with opener as f:
        for line in f:
            n += 1
            if n % 1_000_000 == 0:
                print(f'  {n:,} lines, {time.time() - t0:.0f} s; kept {kept}', flush=True)
            l = top_lang(line)
            if l == 'en':
                if '"translations"' not in line: continue
                o = loads(line)
                rows = []
                for t in o.get('translations', []):
                    c = t.get('lang_code') or t.get('code')
                    if c in want and t.get('word'):
                        rows.append([c, t['word'], t.get('sense', ''), [x for x in t.get('tags', []) if x not in SKIP_TAGS]])
                if rows:
                    tr.write(json.dumps([o['word'], o.get('pos', ''), rows], ensure_ascii=False) + '\n'); kept['en'] += 1
                continue
            if l not in want: continue
            o = loads(line)
            e, formof = compact(o)
            # inflected forms: from the 'inflection of' senses, and from the entry's own table
            for lemma, lab in formof:
                fout[l].write(json.dumps([o['word'], lemma, lab, e['p']], ensure_ascii=False) + '\n')
            for w, lab in e.get('f', []):
                if w != e['w'] and ' ' not in w.strip():
                    fout[l].write(json.dumps([w, e['w'], lab, e['p']], ensure_ascii=False) + '\n')
            if 's' in e:
                out[l].write(json.dumps(e, ensure_ascii=False) + '\n'); kept[l] += 1
    for x in list(out.values()) + list(fout.values()) + [tr]: x.close()
    print(f'Pass 1: {n:,} lines in {time.time() - t0:.0f} s; kept {kept}')


# ------------------------------------------------------------------ pass 2: build/tmp → v1
def write_shards(folder, name, rows, keyf):
    """rows sorted by key; shards of about INDEX_SHARD bytes; name.json holds the first key of each shard"""
    first, shard, size, k = [], [], 0, 0
    def flush():
        nonlocal shard, size, k
        if shard:
            dump(f'{folder}/{name}-{k}.json', shard); k += 1; shard, size = [], 0
    last = None
    for r in rows:
        key = keyf(r)
        if size > INDEX_SHARD and key != last: flush()
        if not shard: first.append(key)
        shard.append(r); size += len(json.dumps(r, ensure_ascii=False)) + 1; last = key
    flush()
    dump(f'{folder}/{name}.json', {'shards': k, 'first': first})
    return k


def build_lang(l):
    t0 = time.time()
    lines = []
    with open(f'{TMP}/{l}.jsonl', encoding='utf-8') as f:
        for s in f:
            w = loads(s)['w']
            lines.append((fold(w), w, s.rstrip('\n')))
    lines.sort(key=lambda x: (x[0], x[1]))
    folder = f'{OUT}/{l}'
    if os.path.isdir(folder): shutil.rmtree(folder)
    # text chunks: ids in order, a new chunk every TEXT_CHUNK bytes; starts[] says where each chunk begins
    starts, chunk, size, k = [], [], 0, 0
    os.makedirs(f'{folder}/text', exist_ok=True)
    def flush():
        nonlocal chunk, size, k
        if chunk:
            with open(f'{folder}/text/{k}.json', 'w', encoding='utf-8') as f:
                f.write('{' + ','.join(f'"{i}":{s}' for i, s in chunk) + '}')
            k += 1; chunk, size = [], 0
    heads = {}
    for i, (key, w, s) in enumerate(lines):
        if size > TEXT_CHUNK: flush()
        if not chunk: starts.append(i)
        chunk.append((i, s)); size += len(s)
        heads.setdefault((key, w), []).append(i)
    flush()
    hrows = [[w, ids] for (key, w), ids in sorted(heads.items())]
    nshards = write_shards(folder, 'index', hrows, lambda r: fold(r[0]))
    # forms: one row per (form, lemma) with its descriptions; only lemmas that are entries
    lemmas = {w for (key, w) in heads}
    forms = {}
    with open(f'{TMP}/{l}-forms.jsonl', encoding='utf-8') as f:
        for s in f:
            form, lemma, lab, pos = json.loads(s)
            if lemma not in lemmas or not form.strip(): continue
            d = forms.setdefault((fold(form), form, lemma), [pos, []])
            if lab and lab not in d[1] and len(d[1]) < 8: d[1].append(lab)
    frows = [[form, lemma, pos, labs] for (key, form, lemma), (pos, labs) in sorted(forms.items())]
    nforms = write_shards(folder, 'forms', frows, lambda r: fold(r[0]))
    print(f'  {NAMES[l]}: {len(lines):,} entries, {len(hrows):,} headwords in {nshards} shards, {k} text chunks; '
          f'{len(frows):,} inflected forms in {nforms} shards ({time.time() - t0:.0f} s)')
    return {'entries': len(lines), 'headwords': len(hrows), 'forms': len(frows), 'starts': starts}, lines


GLOSS_CUT = re.compile(r'\([^)]*\)|\[[^\]]*\]')
def gloss_words(g):
    """the English words a gloss offers as equivalents: 'to go; to travel (by vehicle)' → go, travel"""
    g = GLOSS_CUT.sub('', g)
    out = []
    for part in re.split(r'[;,]', g):
        p = part.strip().strip('.').strip()
        p = re.sub(r'^(to|a|an|the)\s+', '', p, flags=re.I)
        if p and len(p.split()) <= 3 and not re.search(r'[:=]|\bof\b.*\bof\b', p) and len(p) < 40:
            out.append(p)
    return out


def build_en(langs, entries_of):
    """English → L: translation tables first ('t'), then equivalents from the L glosses ('g')"""
    pairs = {l: {} for l in langs}
    with open(f'{TMP}/en-trans.jsonl', encoding='utf-8') as f:
        for s in f:
            word, pos, rows = json.loads(s)
            for c, tw, sense, tags in rows:
                d = pairs[c].setdefault(word, [])
                if len(d) < 300: d.append([tw, sense, pos, tags, 't'])
    for l in langs:
        for key, w, s in entries_of[l]:
            e = json.loads(s)
            if e['p'] in ('name', 'character', 'symbol', 'prefix', 'suffix', 'infix', 'punct'): continue
            for sense in e.get('s', [])[:6]:
                for g in gloss_words(sense['g'][-1]):
                    d = pairs[l].setdefault(g, [])
                    if len(d) < 300 and not any(x[0] == w and x[4] == 't' for x in d): d.append([w, sense['g'][-1], e['p'], [], 'g'])
    info = {}
    for l in langs:
        folder = f'{OUT}/en-{l}'
        if os.path.isdir(folder): shutil.rmtree(folder)
        rows = [[w, v] for w, v in sorted(pairs[l].items(), key=lambda x: (fold(x[0]), x[0]))]
        n = write_shards(folder, 'index', rows, lambda r: fold(r[0]))
        info[l] = len(rows)
        print(f'  English → {NAMES[l]}: {len(rows):,} English words in {n} shards')
    return info


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    langs = LANGS
    for a in sys.argv[1:]:
        if a.startswith('--langs='): langs = [x for x in a.split('=', 1)[1].split(',') if x in LANGS]
    if '--from-tmp' not in sys.argv:
        if not args: sys.exit(__doc__)
        pass1(args[0], langs)
    cat = {'version': 1, 'built': time.strftime('%Y-%m-%d'), 'source': 'English Wiktionary via Wiktextract (kaikki.org)',
           'licence': 'CC BY-SA 3.0 and GFDL (Wiktionary)', 'langs': {}}
    entries_of = {}
    for l in langs:
        info, entries_of[l] = build_lang(l)
        cat['langs'][l] = {'name': NAMES[l], 'native': NATIVE[l], **info}
    en = build_en(langs, entries_of)
    for l in langs: cat['langs'][l]['english'] = en[l]
    dump(f'{OUT}/catalog.json', cat)
    if '--keep' not in sys.argv and '--from-tmp' not in sys.argv: shutil.rmtree('build')
    print('Done.')


if __name__ == '__main__':
    main()

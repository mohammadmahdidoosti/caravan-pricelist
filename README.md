# caravan-pricelist

Supplier price lists for [caravansanat.com](https://caravansanat.com): a supplier sends whatever he has — a PDF
catalog, an Excel sheet, a photo of a printed list, or single product photos with the price on them — and this
service turns it into rows matched to **that supplier's own offers** on the site. The site shows the rows
(green = sure, yellow = a person decides, new = not on the site yet) and applies the approved prices itself.

Reading and matching are copied (and trimmed) from `product-crawler` (`crawler/pricelist.py`), so the two stay
independent: this service never touches the site's database and never writes prices.

## Principles (owner, 2 Dec 2026)

Every lesson from a reviewed list becomes a rule here and a test in `tests/`, so the next list needs less watching.

1. **The catalog is the reference** for prices and names. A sure row is applied at the catalog's price even when it
   is far from the site's; only a doubtful *reading* waits for a person.
2. **A code beats a name.** A row's own model code found in exactly one product of the right maker is green, also a
   short code (SD, HDS, SHD) — unless the two are different kinds (smoke / heat / multi / gas / CO).
3. **One code can be several products** (S2-200 smoke, heat, multi; 8-Zone of two makers). Each keeps its own row
   (stable key `CODE~hash`); the site product goes to the row that fits it; a sibling gets the product whose code is
   its code with the kind letters inside (S2-CMD-200), else it is new.
4. **One product, one row.** A product a sure row holds is not guessed for another row.
5. **A guess far from the catalog's price is another product**: a name match (not a code, not a person's pick)
   more than 50% away with another code, or more than 100% (50% for a yellow guess) with none, becomes new.
6. **No price, no question.** «استعلام» / «سفارشی» rows are set aside, never asked about.
7. **One maker in two scripts** («sens» = «سنس», «Tesla» = «تسلا»).
8. **Read again only where needed.** A page that lost rows (codes its second reading saw with a price its rows
   lack) is read again alone, once; an empty answer (a model gone or down) never replaces a real reading.
10. **A far reading waits.** A sure row more than 50% from the site's price is pre-ticked only when the PDF's own
   text printed that number or the older list in the same upload had the code within 25%; a ×10 gap is flagged as a
   dropped or extra zero (نوین تکنیک: 10.770.000.000 read as 1.077.000.000).
11. **Seller's terms beside the list** («از لیست ۱۰ درصد کم بشه») set the list's factor (core `Pricelist::factor`).
12. **No duplicate products.** Before a new product is made, the site's titles are searched for the exact code of the
    same maker (core `on_site_title`); the same product listed twice takes the row's price on every listing.
13. **A doubtful photo is no photo.** The automatic publisher publishes any draft with a photo, so a catalog
    cut-out that is blank, a line, or one flat tint (a pink page) is dropped; the page's own tint is background.
9. **A borrowed photo must be the same maker and the same kind** (core: `Pricelist::photo_fits`); otherwise the
   new product stays a draft without a photo, and the automatic publisher leaves it alone.

## API

| | |
|---|---|
| `GET /health` | `{"ok": true, "model": "...", "key": true}` |
| `POST /jobs/pull` | JSON `{meta_url, files:[{url,name}]}`: the service downloads the meta and the files from the site (whose server in Iran cannot upload abroad). Only hosts in `PL_PULL_HOSTS` |
| `POST /jobs` | multipart: `files` (1–40 × PDF/xlsx/csv/jpg/png/webp, ≤ 30 MB) + `meta` (JSON, below) → `{"id": "..."}` |
| `GET /jobs/{id}` | status `queued → reading → matching → done / failed`, `progress`, and `result` when done |

Every call but `/health` needs the header `X-PL-Token`.

`meta`:
```json
{"supplier_id": 851, "unit_hint": "auto|toman|rial", "big_pct": 20,
 "offers": [{"offer_id": 1, "product_id": 2, "variation_id": 0, "name": "...", "sku": "...", "toman": 4800000}],
 "aliases": {"<row key>": "<offer_id>"},
 "callback_url": "https://.../optional"}
```

`result.rows[]`: `key, model, name, price (as printed), unit, toman, stock (yes|no|''), list_date, file, note,
status (green|yellow|new), how, offers[] (the match), cands[] (choices), change_pct, big`.
`result.not_in_list[]`: the supplier's offers no row reached.

## Environment (Coolify)

| variable | |
|---|---|
| `OPENROUTER_API_KEY` | vision/text model (OpenRouter) — **never in git** |
| `PL_TOKEN` | shared secret with the site — **never in git** |
| `PL_MODEL` | default `deepseek/deepseek-v4.1-flash` |
| `PL_DATA_DIR` | default `/data` (mount a volume) |
| `PL_PULL_HOSTS` | hosts /jobs/pull may download from (default `caravansanat.com`) |
| `PL_KEEP_DAYS` | uploaded files are deleted after this many days (default 30) |

Supplier files are business data: they stay on the server volume and are git-ignored.

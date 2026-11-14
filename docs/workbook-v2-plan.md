# Workbook v2 plan (accountant-style input file)

Goal: replace the v1 import template with a workbook that looks like the accountant's own file (`Qoy_fura_110_res__Nodir.xlsx`, kept outside the repo) but has a fixed shape the parser can read. Nobody uses the app yet, so existing code, migrations and demo data may be replaced; remove whatever v2 makes obsolete.

## Decisions

| # | Decision |
|---|---|
| 1 | The accountant keeps calculating in Excel for now: the template keeps live formulas (net kg, sums, debt, `итого`, `Обш`, `Таннарх`). The parser reads input cells only; the app recomputes everything. |
| 2 | One sheet per sales day, named `N-кун`. The template ships with 4; the parser reads every sheet matching `^\d+-кун` (day = N) and ignores empty ones. |
| 3 | Payments are part of the trip file: the paid column on sale rows plus the `Банк` and `Касса` sheets. They carry `trip_id`; replacing a trip replaces its payments. Payments entered in the bot or app have no `trip_id` and are never touched by a re-upload. |
| 4 | "Naxtga" = paid in cash on the spot, not a client. Modeled as a reserved system client `Нахт` whose sale rows get an automatic full cash payment, so its balance stays 0 and it is hidden from client and debtor lists. |
| 5 | Per-row discount: a sale row may override the product default with a total discount kg (the accountant sometimes types the total, not kg per head); stored as `sale.discount_kg` (replaces `discount_per_head`). |
| 6 | New animal type `quzi_quchqor` (his `Quzi-Quchqor` block and product `QO'Z-QO'CH (-1KG)`); `Сон` is an optional purchase block. |
| 7 | Notebook reconciliation is a formula-only optional sheet `Сверка`; the parser ignores it. |
| 8 | Product codes accept the accountant's spellings and normalize to the catalog (case, spaces, parentheses). |
| 9 | Migrations are squashed into one new baseline; the local database is recreated. |
| 10 | Real client names stay out of the repo; demo files use fictional clients. |
| 11 | Purchase rows may be corrections: negative heads and weight (the accountant's file has one), signs must agree; a blank purchase date takes the previous row's date. Day-sheet prices may be blank for free by-product lines. |

## v2 workbook contract (sheets)

| Sheet | Input cells | Stored as |
|---|---|---|
| `Рейс` | number, departure date, arrival date, KZT and USD rates, note | `trip` |
| `Закуп` | per animal-type block: date, heads, scale kg, batch discount kg, price KZT/kg | `purchase` |
| `Расходы` | item, qty, unit price, currency, note | `expense` |
| `N-кун` | date (header), client, product, heads, gross kg, price (thousand UZS/kg), discount per head (optional), paid, payment method (optional, default cash), note | `sale` (+ `payment` when paid > 0) |
| `Збой` | client, product, kg, price, paid, note | `sale` (by-product), `payment` |
| `Банк`, `Касса` | date, client, amount, method or note | `payment` |
| `клент` | client list used by dropdowns | not stored (clients are created from used names) |
| `Обш`, `Таннарх`, `Сверка` | formulas only | not stored |

Exact headers, column order and cell positions are fixed in `excel/template_spec.py` in Phase 17 (derived from the accountant's file) and then become the contract.

## Phases

| # | Phase | Depends on | Done when |
|---|---|---|---|
| 16 | **Schema and domain** (Done): squash migrations to one baseline; add `payment.trip_id` (nullable, cascade), `AnimalType.QUZI_QUCHQOR`, new product and aliases, `Нахт` client in the seed; `Sale` stores the discount override; calculations accept per-row discount and the `Сон` block; hide `Нахт` from client and debtor queries. | - | Fresh DB at the new baseline; `alembic check` clean; ruff clean; calculations produce the 110 totals from hand-built input. |
| 17 | **Template v2** (Done): rewrite `template_spec.py` and `template_builder.py` (his sheet names, headers, formula cells, dropdowns, protected formula cells, instructions); remove v1 spec, files and the old build scripts. | 16 | A generated blank and a filled sample open with correct formulas; spec is the single source for builder and parser. |
| 18 | **Parser and save** (Done): read the v2 workbook (day sheets, blocks, payment sheets, aliases, client matching), compare against Excel cached sums with a small tolerance and warn on mismatch; `save_trip` creates sales, payments (with `trip_id`) and replaces both on re-upload; preview shows payments and warnings. | 17 | A 110-equivalent fictional file reproduces the reference totals (sales, purchase, expenses, profit, cost per kg by type); re-upload leaves row counts unchanged; manual payments untouched. |
| 19 | **Bot and API** (Done): update the bot upload flow, `/template`, API schemas, trip form input and `trips`/`uploads` routers for v2 fields; reports include trip payments. | 18 | Upload through the bot and API gives identical results; reports match the preview. |
| 20 | **Mini App** (Done except payments on the trip page): update the trip form (discount override, paid and method, payments section, new type and product), the Excel loader, and trip page payments. | 19 | `npm run lint`, `typecheck`, `build` pass; manual form entry equals the file import for the same trip. |
| 21 | **Demo data and docs** (Done): fictional v2 demo files and `load_demo.py`; update `architecture.md`, `AGENTS.md`, README and the superseded phase briefs. | 20 | Demo loads cleanly; docs describe only implemented behavior. |

## Risks

- **Payment ownership.** A re-upload deletes the trip's payments, so edits made to them elsewhere are lost; manual payments stay safe because they have no `trip_id`.
- **Formula cells vs inputs.** If the accountant overwrites a formula cell, the parser ignores it, and the cached-sum comparison is what exposes it.
- **Float residue.** Excel sums differ from app sums by up to about 1 so'm per row; the tolerance is set per file, not per row.
- **Client names.** Matching stays by normalized name; the preview lists new clients so typos are caught before saving.

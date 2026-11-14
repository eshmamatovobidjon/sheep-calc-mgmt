import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { useBlocker } from 'react-router'
import { ApiError, api, errorDetails, type TripFormValues, type TripPreview } from '../api'
import { ErrorState, Loading } from '../components'
import { formatAmount, formatDate, formatPercent, formatUzs } from '../format'
import { useSingleFlight } from '../hooks'
import { setClosingConfirmation } from '../telegram'
import { t } from '../texts'
import { ExpenseEditor, Input, PaymentEditor, PurchaseEditor, RowSummary, SaleEditor } from './editors'
import { errorCounts, locate, newRow, type Section } from './values'

type Tab = 'trip' | Section | 'review'

const TABS: { value: Tab; label: string }[] = [
  { value: 'trip', label: t.tabTrip },
  { value: 'purchases', label: t.tabPurchases },
  { value: 'expenses', label: t.tabExpenses },
  { value: 'sales', label: t.tabSales },
  { value: 'payments', label: t.tabPayments },
  { value: 'review', label: t.tabReview },
]

/**
 * Whole-trip form with the Excel template's fields and units. Saving replaces the trip with the
 * same number, exactly like uploading a file. Used for new trips and for editing.
 */
export function TripForm({
  title,
  initial,
  onSaved,
  uploadId,
  originalNumber,
  intro,
}: {
  title: string
  initial: TripFormValues
  onSaved: (number: number) => void
  /** Set when the values came from an uploaded file: saving links the trip to it. */
  uploadId?: number
  /** Set when editing an existing trip. */
  originalNumber?: number
  intro?: ReactNode
}) {
  const queryClient = useQueryClient()
  const once = useSingleFlight()
  const catalog = useQuery({ queryKey: ['catalog'], queryFn: api.catalog, staleTime: Infinity })
  const [start] = useState(initial)
  const [form, setForm] = useState(initial)
  const [tab, setTab] = useState<Tab>('trip')
  const [open, setOpen] = useState<number | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [checked, setChecked] = useState<{ form: TripFormValues; preview: TripPreview } | null>(null)
  const dirty = form !== start
  const leaving = useRef(false)

  useEffect(() => {
    setClosingConfirmation(dirty)
    return () => setClosingConfirmation(false)
  }, [dirty])
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && !leaving.current && currentLocation.pathname !== nextLocation.pathname,
  )

  const preview = useMutation({
    mutationFn: (values: TripFormValues) => api.previewTrip(values),
    onSuccess: (result, values) => {
      setErrors({})
      setChecked({ form: values, preview: result })
    },
    onError: (error) => {
      setChecked(null)
      setErrors(error instanceof ApiError ? error.fields : {})
    },
  })
  const save = useMutation({
    mutationFn: ({ number, values }: { number: number; values: TripFormValues }) =>
      api.saveTrip(number, values, uploadId),
    onSuccess: async (result) => {
      await Promise.all(
        ['trips', 'trip', 'clients', 'client', 'ledger'].map((key) =>
          queryClient.invalidateQueries({ queryKey: [key] }),
        ),
      )
      leaving.current = true
      onSaved(result.number)
    },
  })

  if (catalog.isPending) return <Loading />
  if (catalog.isError) return <ErrorState error={catalog.error} onRetry={() => catalog.refetch()} />

  const fresh = checked !== null && checked.form === form
  const counts = errorCounts(errors)

  const goTo = (path: string) => {
    const { section, index } = locate(path)
    setTab(section as Tab)
    setOpen(index)
  }
  const update = (change: (draft: TripFormValues) => TripFormValues) => setForm((prev) => change(prev))
  const setHeader = (key: keyof TripFormValues['trip'], value: string) =>
    update((f) => ({ ...f, trip: { ...f.trip, [key]: value } }))
  const setCell = (section: Section, index: number, key: string, value: string) =>
    update((f) => ({
      ...f,
      [section]: f[section].map((row, i) => (i === index ? { ...row, [key]: value } : row)),
    }))
  const addRow = (section: Section) => {
    update((f) => {
      const rows = {
        purchases: () => newRow(f, 'purchases'),
        expenses: () => newRow(f, 'expenses'),
        sales: () => newRow(f, 'sales'),
        payments: () => newRow(f, 'payments'),
      }
      return { ...f, [section]: [...f[section], rows[section]()] }
    })
    setOpen(form[section].length)
  }
  const removeRow = (section: Section, index: number) => {
    update((f) => ({ ...f, [section]: f[section].filter((_, i) => i !== index) }))
    setOpen(null)
  }
  const err = (path: string) => errors[path]

  const rows = (section: Section, summary: (index: number) => ReactNode, editor: (index: number) => ReactNode) => (
    <>
      {err(section) && <p className="field-error">{err(section)}</p>}
      {form[section].length === 0 && <p className="muted">{t.noRows}</p>}
      <ol className="form-rows">
        {form[section].map((_, index) => {
          const hasError = Object.keys(errors).some((p) => p.startsWith(`${section}[${index}].`))
          return (
            <li key={index} className={`form-row${open === index ? ' open' : ''}`}>
              <button type="button" className="row-toggle" onClick={() => setOpen(open === index ? null : index)}>
                <span className="muted small">{index + 1}.</span>
                <RowSummary hasError={hasError}>{summary(index)}</RowSummary>
              </button>
              {open === index && (
                <div className="form-row-editor">
                  {editor(index)}
                  <div className="actions">
                    <button type="button" className="button secondary" onClick={() => setOpen(null)}>
                      {t.done}
                    </button>
                    <button type="button" className="button danger" onClick={() => removeRow(section, index)}>
                      {t.deleteRow}
                    </button>
                  </div>
                </div>
              )}
            </li>
          )
        })}
      </ol>
      <button type="button" className="button wide-inline secondary" onClick={() => addRow(section)}>
        + {t.addRow}
      </button>
    </>
  )

  const result = (section: Exclude<Section, 'payments'>, index: number) =>
    fresh ? checked.preview[section][index] : undefined
  const products = new Map(catalog.data.products.map((p) => [p.code, p.name]))

  return (
    <div className="card form trip-form">
      <h1>{title}</h1>
      {intro}
      <div className="tabs" role="tablist">
        {TABS.map((item) => (
          <button
            key={item.value}
            type="button"
            role="tab"
            className="chip"
            aria-selected={tab === item.value}
            aria-pressed={tab === item.value}
            onClick={() => {
              setTab(item.value)
              setOpen(null)
            }}
          >
            {item.label}
            {item.value !== 'trip' && item.value !== 'review' && ` (${form[item.value].length})`}
            {counts[item.value] ? ` ⚠${counts[item.value]}` : ''}
          </button>
        ))}
      </div>

      {tab === 'trip' && (
        <div className="grid-2">
          <Input label={t.fNumber} numeric value={form.trip.number} onChange={(v) => setHeader('number', v)} error={err('trip.number')} />
          <Input label={t.fDeparture} type="date" value={form.trip.departure_date} onChange={(v) => setHeader('departure_date', v)} error={err('trip.departure_date')} />
          <Input label={t.fArrival} type="date" value={form.trip.arrival_date} onChange={(v) => setHeader('arrival_date', v)} error={err('trip.arrival_date')} />
          <Input label={t.fRateKzt} numeric value={form.trip.rate_kzt} onChange={(v) => setHeader('rate_kzt', v)} error={err('trip.rate_kzt')} />
          <Input label={t.fRateUsd} numeric value={form.trip.rate_usd} onChange={(v) => setHeader('rate_usd', v)} error={err('trip.rate_usd')} />
          <Input label={t.fNote} value={form.trip.note} onChange={(v) => setHeader('note', v)} error={err('trip.note')} maxLength={1000} />
        </div>
      )}

      {tab === 'purchases' &&
        rows(
          'purchases',
          (i) => {
            const r = form.purchases[i]
            const res = result('purchases', i)
            return `${r.date ? formatDate(r.date) : '↑'} · ${r.animal_type || '—'} · ${r.heads || '?'} гол. · ${r.gross_kg || '?'} кг${res ? ` → ${formatAmount(res.net_kg ?? '')} кг, ${formatUzs(res.amount_uzs)}` : ''}`
          },
          (i) => (
            <PurchaseEditor
              row={form.purchases[i]}
              set={(key, value) => setCell('purchases', i, key, value)}
              error={(key) => err(`purchases[${i}].${key}`)}
              catalog={catalog.data}
            />
          ),
        )}

      {tab === 'expenses' &&
        rows(
          'expenses',
          (i) => {
            const r = form.expenses[i]
            const res = result('expenses', i)
            return `${r.item || '—'} · ${r.qty || '1'} × ${r.unit_price || '?'} ${r.currency}${res ? ` = ${formatUzs(res.amount_uzs)}` : ''}`
          },
          (i) => (
            <ExpenseEditor
              row={form.expenses[i]}
              set={(key, value) => setCell('expenses', i, key, value)}
              error={(key) => err(`expenses[${i}].${key}`)}
              catalog={catalog.data}
            />
          ),
        )}

      {tab === 'sales' &&
        rows(
          'sales',
          (i) => {
            const r = form.sales[i]
            const res = result('sales', i)
            return `${t.dayN(r.day || '?')} · ${r.client || '—'} · ${products.get(r.product) ?? (r.product || '—')} · ${r.gross_kg || '?'} кг × ${r.price_thousand_uzs || '?'} ${t.thousand}${res ? ` = ${formatUzs(res.amount_uzs)}` : ''}${r.paid_thousand_uzs ? ` · ${t.paidShort} ${r.paid_thousand_uzs} ${t.thousand}` : ''}`
          },
          (i) => (
            <SaleEditor
              row={form.sales[i]}
              set={(key, value) => setCell('sales', i, key, value)}
              error={(key) => err(`sales[${i}].${key}`)}
              catalog={catalog.data}
            />
          ),
        )}

      {tab === 'payments' &&
        rows(
          'payments',
          (i) => {
            const r = form.payments[i]
            return `${formatDate(r.date || null)} · ${r.client || '—'} · ${r.amount_uzs ? formatUzs(r.amount_uzs) : '?'}${r.payment_method ? ` · ${r.payment_method}` : ''}`
          },
          (i) => (
            <PaymentEditor
              row={form.payments[i]}
              set={(key, value) => setCell('payments', i, key, value)}
              error={(key) => err(`payments[${i}].${key}`)}
              catalog={catalog.data}
            />
          ),
        )}

      {tab === 'review' && (
        <div className="review">
          {!fresh && <p className="muted">{checked ? t.changedSinceCheck : t.checkFirst}</p>}
          {preview.isError && (
            <div className="field-error" role="alert">
              <p>{errorDetails(preview.error).message}</p>
              {Object.keys(errors).length > 0 && (
                <>
                  <p>{t.errorsIn(Object.keys(errors).length)}</p>
                  <ul className="error-list">
                    {Object.entries(errors).map(([path, message]) => (
                      <li key={path}>
                        <button type="button" className="link-button" onClick={() => goTo(path)}>
                          {describePath(path)}: {message}
                        </button>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}
          {fresh && <PreviewSummary preview={checked.preview} originalNumber={originalNumber} />}
          {save.isError && (
            <p className="field-error" role="alert">
              {errorDetails(save.error).message}
            </p>
          )}
          <div className="actions">
            <button
              type="button"
              className={`button${fresh ? ' secondary' : ''}`}
              disabled={preview.isPending || save.isPending}
              onClick={() => once(() => preview.mutateAsync(form))}
            >
              {preview.isPending ? t.checking : t.check}
            </button>
            {fresh && (
              <button
                type="button"
                className="button"
                disabled={save.isPending}
                onClick={() => once(() => save.mutateAsync({ number: checked.preview.number, values: checked.form }))}
              >
                {save.isPending ? t.saving : t.saveTrip}
              </button>
            )}
          </div>
        </div>
      )}

      {blocker.state === 'blocked' && (
        <div className="leave-bar" role="alertdialog" aria-label={t.leaveTitle}>
          <span>{t.leaveTitle}</span>
          <div className="actions">
            <button type="button" className="button danger" onClick={() => blocker.proceed()}>
              {t.leave}
            </button>
            <button type="button" className="button secondary" onClick={() => blocker.reset()}>
              {t.stay}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

const SECTION_LABELS: Record<string, string> = {
  trip: t.tabTrip,
  purchases: t.tabPurchases,
  expenses: t.tabExpenses,
  sales: t.tabSales,
  payments: t.tabPayments,
}

function describePath(path: string): string {
  const { section, index } = locate(path)
  const label = SECTION_LABELS[section] ?? section
  return index === null ? label : `${label}, ${t.rowN(index + 1)}`
}

function Change({ was, now, money }: { was: string | null; now: string | null; money?: boolean }) {
  const show = (value: string | null) => (money ? formatUzs(value ?? '0') : formatPercent(value))
  if (was === now) return <>{show(now)}</>
  return (
    <>
      <span className="muted">{show(was)}</span> → <strong>{show(now)}</strong>
    </>
  )
}

function PreviewSummary({ preview, originalNumber }: { preview: TripPreview; originalNumber?: number }) {
  const old = preview.existing
  return (
    <>
      {originalNumber !== undefined && preview.number !== originalNumber && (
        <p className="warning" role="status">
          {t.numberChanged(originalNumber, preview.number)}
        </p>
      )}
      {preview.replaces_existing && (
        <p className="warning" role="status">
          {t.replaces(preview.number)}
        </p>
      )}
      {old && <p className="muted small">{t.wasNow}:</p>}
      <dl className="facts">
        <dt>{t.purchases}</dt>
        <dd className="num">
          {t.heads(preview.purchased_heads)}, {formatAmount(preview.purchased_net_kg)} {t.kg}
          <br />
          {formatUzs(preview.purchases_uzs)}
        </dd>
        <dt>{t.expenses}</dt>
        <dd className="num">{formatUzs(preview.expenses_uzs)}</dd>
        <dt>{t.tabSales}</dt>
        <dd className="num">
          {t.heads(preview.sold_heads)}, {formatAmount(preview.sold_net_kg)} {t.kg}
          <br />
          {t.saleLines}: {preview.sale_lines}, {t.clientsCount}: {preview.clients}
        </dd>
        {preview.payments_count > 0 && (
          <>
            <dt>{t.tripPaymentsTitle}</dt>
            <dd className="num">
              {preview.payments_count} · {formatUzs(preview.payments_uzs)}
            </dd>
          </>
        )}
        <dt>{t.revenue}</dt>
        <dd className="num">{old ? <Change was={old.revenue} now={preview.revenue} money /> : formatUzs(preview.revenue)}</dd>
        <dt>{t.cost}</dt>
        <dd className="num">{old ? <Change was={old.cost} now={preview.cost} money /> : formatUzs(preview.cost)}</dd>
        <dt>{t.profit}</dt>
        <dd className={`num ${preview.profit.startsWith('-') ? 'balance-debt' : 'balance-credit'}`}>
          {old ? <Change was={old.profit} now={preview.profit} money /> : formatUzs(preview.profit)}
        </dd>
        <dt>{t.marginOnCost}</dt>
        <dd className="num">{old ? <Change was={old.margin_pct} now={preview.margin_pct} /> : formatPercent(preview.margin_pct)}</dd>
      </dl>
      {preview.warnings.length > 0 && (
        <div className="warning" role="status">
          <p>{t.fileWarnings}:</p>
          <ul className="error-list">
            {preview.warnings.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      )}
      {preview.new_client_names.length > 0 && (
        <p className="muted small">
          {t.newClients}: {preview.new_client_names.join(', ')}
        </p>
      )}
    </>
  )
}

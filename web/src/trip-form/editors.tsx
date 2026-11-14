import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import {
  api,
  type Catalog,
  type ExpenseValues,
  type PaymentValues,
  type PurchaseValues,
  type SaleValues,
} from '../api'
import { Field } from '../components'
import { t } from '../texts'

type InputProps = {
  label: string
  value: string
  onChange: (value: string) => void
  error?: string
  hint?: string
  type?: 'text' | 'date'
  numeric?: boolean
  list?: string
  maxLength?: number
}

export function Input({ label, value, onChange, error, hint, type = 'text', numeric, list, maxLength = 100 }: InputProps) {
  return (
    <Field label={label} error={error} hint={hint}>
      <input
        className={`input${numeric ? ' num' : ''}${error ? ' invalid' : ''}`}
        type={type}
        inputMode={numeric ? 'decimal' : undefined}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        list={list}
        maxLength={maxLength}
        autoComplete="off"
        aria-invalid={Boolean(error)}
      />
    </Field>
  )
}

export function Select({
  label,
  value,
  onChange,
  options,
  error,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  options: { value: string; label: string }[]
  error?: string
}) {
  return (
    <Field label={label} error={error}>
      <select
        className={`input${error ? ' invalid' : ''}`}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-invalid={Boolean(error)}
      >
        <option value="">{t.choose}</option>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </Field>
  )
}

type EditorProps<T> = {
  row: T
  set: (key: keyof T & string, value: string) => void
  error: (key: keyof T & string) => string | undefined
  catalog: Catalog
}

export function PurchaseEditor({ row, set, error, catalog }: EditorProps<PurchaseValues>) {
  return (
    <>
      <div className="grid-2">
        <Input
          label={t.fDate}
          type="date"
          value={row.date}
          onChange={(v) => set('date', v)}
          error={error('date')}
          hint={t.purchaseDateHint}
        />
        <Select
          label={t.fType}
          value={row.animal_type}
          onChange={(v) => set('animal_type', v)}
          options={catalog.animal_types.map((o) => ({ value: o.label, label: o.label }))}
          error={error('animal_type')}
        />
        <Input
          label={t.fHeads}
          numeric
          value={row.heads}
          onChange={(v) => set('heads', v)}
          error={error('heads')}
          hint={t.correctionHint}
        />
        <Input label={t.fGross} numeric value={row.gross_kg} onChange={(v) => set('gross_kg', v)} error={error('gross_kg')} />
        <Input
          label={t.fDiscountBatch}
          numeric
          value={row.discount_kg}
          onChange={(v) => set('discount_kg', v)}
          error={error('discount_kg')}
        />
        <Input label={t.fPriceKzt} numeric value={row.price_kzt} onChange={(v) => set('price_kzt', v)} error={error('price_kzt')} />
      </div>
    </>
  )
}

export function ExpenseEditor({ row, set, error, catalog }: EditorProps<ExpenseValues>) {
  return (
    <>
      <Input label={t.fItem} value={row.item} onChange={(v) => set('item', v)} error={error('item')} />
      <div className="grid-2">
        <Input label={t.fQty} numeric value={row.qty} onChange={(v) => set('qty', v)} error={error('qty')} />
        <Input
          label={t.fUnitPrice}
          numeric
          value={row.unit_price}
          onChange={(v) => set('unit_price', v)}
          error={error('unit_price')}
        />
        <Select
          label={t.fCurrency}
          value={row.currency}
          onChange={(v) => set('currency', v)}
          options={catalog.currencies.map((o) => ({ value: o.label, label: o.label }))}
          error={error('currency')}
        />
      </div>
      <Input label={t.fNote} value={row.note} onChange={(v) => set('note', v)} error={error('note')} maxLength={1000} />
    </>
  )
}

function ClientSuggestions({ id, query }: { id: string; query: string }) {
  const q = query.trim()
  const matches = useQuery({
    queryKey: ['clients', q, 'all', 'suggest'],
    queryFn: () => api.clients({ q, filter: 'all', offset: 0, limit: 10 }),
    enabled: q.length >= 2,
  })
  return (
    <datalist id={id}>
      {matches.data?.items.map((client) => <option key={client.id} value={client.name} />)}
    </datalist>
  )
}

export function SaleEditor({ row, set, error, catalog }: EditorProps<SaleValues>) {
  const product = catalog.products.find((p) => p.code === row.product)
  const isAnimal = product ? product.animal_type !== null : true
  return (
    <>
      <div className="grid-2">
        <Input label={t.fDay} numeric value={row.day} onChange={(v) => set('day', v)} error={error('day')} />
        <Input label={t.fDate} type="date" value={row.date} onChange={(v) => set('date', v)} error={error('date')} />
      </div>
      <Input
        label={t.fClient}
        value={row.client}
        onChange={(v) => set('client', v)}
        error={error('client')}
        list="client-suggestions"
      />
      <ClientSuggestions id="client-suggestions" query={row.client} />
      <div className="grid-2">
        <Select
          label={t.fProduct}
          value={row.product}
          onChange={(v) => set('product', v)}
          options={catalog.products.map((p) => ({ value: p.code, label: `${p.name} (${p.code})` }))}
          error={error('product')}
        />
        {isAnimal && (
          <Input label={t.fHeadsAnimal} numeric value={row.heads} onChange={(v) => set('heads', v)} error={error('heads')} />
        )}
        <Input label={t.fGross} numeric value={row.gross_kg} onChange={(v) => set('gross_kg', v)} error={error('gross_kg')} />
        <Input
          label={t.fPriceThousand}
          numeric
          value={row.price_thousand_uzs}
          onChange={(v) => set('price_thousand_uzs', v)}
          error={error('price_thousand_uzs')}
          hint={t.priceThousandHint}
        />
        {isAnimal && (
          <>
            <Input
              label={t.fDiscountPerHead}
              numeric
              value={row.discount_per_head}
              onChange={(v) => set('discount_per_head', v)}
              error={error('discount_per_head')}
              hint={product ? t.discountDefault(product.discount_per_head) : undefined}
            />
            <Input
              label={t.fDiscountTotal}
              numeric
              value={row.discount_total_kg}
              onChange={(v) => set('discount_total_kg', v)}
              error={error('discount_total_kg')}
              hint={t.discountTotalHint}
            />
          </>
        )}
        <Input
          label={t.fPaidThousand}
          numeric
          value={row.paid_thousand_uzs}
          onChange={(v) => set('paid_thousand_uzs', v)}
          error={error('paid_thousand_uzs')}
          hint={t.paidHint}
        />
        <MethodSelect value={row.payment_method} onChange={(v) => set('payment_method', v)} error={error('payment_method')} catalog={catalog} />
      </div>
      <Input label={t.fNote} value={row.note} onChange={(v) => set('note', v)} error={error('note')} maxLength={1000} />
    </>
  )
}

function MethodSelect({
  value,
  onChange,
  error,
  catalog,
}: {
  value: string
  onChange: (value: string) => void
  error?: string
  catalog: Catalog
}) {
  return (
    <Select
      label={t.fMethod}
      value={value}
      onChange={onChange}
      options={catalog.payment_methods.map((o) => ({ value: o.label, label: o.label }))}
      error={error}
    />
  )
}

export function PaymentEditor({ row, set, error, catalog }: EditorProps<PaymentValues>) {
  return (
    <>
      <div className="grid-2">
        <Input label={t.fDate} type="date" value={row.date} onChange={(v) => set('date', v)} error={error('date')} />
        <Input label={t.fAmountUzs} numeric value={row.amount_uzs} onChange={(v) => set('amount_uzs', v)} error={error('amount_uzs')} />
      </div>
      <Input
        label={t.fClient}
        value={row.client}
        onChange={(v) => set('client', v)}
        error={error('client')}
        list="payment-client-suggestions"
      />
      <ClientSuggestions id="payment-client-suggestions" query={row.client} />
      <MethodSelect value={row.payment_method} onChange={(v) => set('payment_method', v)} error={error('payment_method')} catalog={catalog} />
      <Input label={t.fNote} value={row.note} onChange={(v) => set('note', v)} error={error('note')} maxLength={1000} />
    </>
  )
}

/** One-line summary of a collapsed row. */
export function RowSummary({ children, hasError }: { children: ReactNode; hasError: boolean }) {
  return (
    <span className={`row-summary${hasError ? ' balance-debt' : ''}`}>
      {hasError ? '⚠ ' : ''}
      {children}
    </span>
  )
}

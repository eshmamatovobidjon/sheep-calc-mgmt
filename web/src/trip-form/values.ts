import type {
  ExpenseValues,
  PaymentValues,
  PurchaseValues,
  SaleValues,
  TripFormValues,
  TripHeaderValues,
} from '../api'

export type Section = 'purchases' | 'expenses' | 'sales' | 'payments'

export const emptyHeader = (): TripHeaderValues => ({
  number: '',
  departure_date: '',
  arrival_date: '',
  rate_kzt: '',
  rate_usd: '',
  note: '',
})

export const emptyTrip = (): TripFormValues => ({
  trip: emptyHeader(),
  purchases: [],
  expenses: [],
  sales: [],
  payments: [],
})

/** New row; dates, day, product and method repeat the previous row, never quantities or money. */
export function newRow(form: TripFormValues, section: 'purchases'): PurchaseValues
export function newRow(form: TripFormValues, section: 'expenses'): ExpenseValues
export function newRow(form: TripFormValues, section: 'sales'): SaleValues
export function newRow(form: TripFormValues, section: 'payments'): PaymentValues
export function newRow(form: TripFormValues, section: Section) {
  if (section === 'purchases') {
    const last = form.purchases.at(-1)
    return {
      date: last?.date ?? form.trip.departure_date,
      animal_type: '',
      heads: '',
      gross_kg: '',
      discount_kg: '',
      price_kzt: '',
    }
  }
  if (section === 'expenses') {
    return { item: '', qty: '', unit_price: '', currency: form.expenses.at(-1)?.currency ?? '', note: '' }
  }
  if (section === 'payments') {
    const last = form.payments.at(-1)
    return {
      date: last?.date ?? '',
      client: '',
      amount_uzs: '',
      payment_method: last?.payment_method ?? '',
      note: '',
    }
  }
  const last = form.sales.at(-1)
  return {
    day: last?.day ?? '1',
    date: last?.date ?? '',
    client: '',
    product: last?.product ?? '',
    heads: '',
    gross_kg: '',
    price_thousand_uzs: '',
    discount_per_head: '',
    discount_total_kg: '',
    paid_thousand_uzs: '',
    payment_method: '',
    note: '',
  }
}

/** Number of server errors per form section ("trip" for the header). */
export function errorCounts(errors: Record<string, string>): Record<string, number> {
  const counts: Record<string, number> = {}
  for (const path of Object.keys(errors)) {
    const section = path.split(/[.[]/)[0]
    counts[section] = (counts[section] ?? 0) + 1
  }
  return counts
}

/** "sales[3].gross_kg" -> { section: "sales", index: 3 }; header paths -> index null. */
export function locate(path: string): { section: string; index: number | null } {
  const match = /^(\w+)(?:\[(\d+)\])?/.exec(path)
  return { section: match?.[1] ?? 'trip', index: match?.[2] !== undefined ? Number(match[2]) : null }
}

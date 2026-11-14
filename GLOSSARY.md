# Sheep Trade

A wholesale sheep-meat business: trucks of animals are bought in Kazakhstan and sold to wholesale clients in Tashkent, mostly on credit. The accountant records each trip, and the system reports what each trip earned and what each client owes.

## Language

### Trading

**Trip**:
One truck of animals bought in Kazakhstan and sold in Tashkent, identified by its trip number (Рейс).
_Avoid_: Reys, Fura, Truck, Load

**Animal type**:
The category an animal is bought under: Sovliq (ewe), Quchqor (ram), Quzi (lamb), Quzi-Quchqor (lamb or ram mix), or Echki (goat).
_Avoid_: Breed, Species, Category

**Сон**:
A cut of meat bought and sold by weight, recorded next to the animal types but not an animal type itself.
_Avoid_: Animal type, Leg (until the accountant confirms the cut)

**Purchase**:
One batch of one animal type bought on one date, with its heads, gross kg, weight discount and price in tenge per kg.
_Avoid_: Batch, Lot, Buy

**Purchase correction**:
A purchase with negative heads and weight that records a return.
_Avoid_: Refund, Reversal

**Trip workbook**:
The Excel file holding everything about one trip; the blank version of it is the **Template**.
_Avoid_: Trip file, Upload, Template (for a filled file)

**Product**:
What is sold to a client, identified by a code such as `SOV (-1KG)`; it carries a default weight discount per head.
_Avoid_: Item, SKU, Goods

**By-product**:
A product sold by weight without a head count, such as charvi or upka (Субпродукт, Збой).
_Avoid_: Offal, Extras

**Sale**:
One line of a product sold to one client on one sales day.
_Avoid_: Shipment, Order

**Sales day**:
The nth day on which a trip's meat is sold (1-кун, 2-кун).
_Avoid_: Day (alone)

**Cash sale**:
A sale paid in full at the moment of sale, recorded under the name Naxtga; it is not a client and never has a balance.
_Avoid_: Naxtga client, Walk-in customer

### Weights and costs

**Gross kg**:
The weight shown on the scale, before any weight discount.
_Avoid_: Scale kg, Brutto

**Weight discount**:
Kilograms removed from the gross weight to reach net weight: per purchase, or per head on a sale (Скидка).
_Avoid_: Discount (alone), Tare, Shrink

**Net kg**:
The gross weight minus the weight discount; the weight that is paid for.
_Avoid_: Clean kg, Toza kg

**Cost per kg**:
The cost of one net kg of an animal type: its purchase cost plus its share of trip expenses, divided by its net kg (Себестоимость).
_Avoid_: Cost price, Tannarx

**Trip expense**:
A cost of running one trip (butcher, loaders, documents, driver), stated in tenge, dollars or so'm.
_Avoid_: Cost (alone), Overhead

**Rate**:
How many so'm one tenge or one dollar is worth, fixed once per trip and used for every conversion in that trip.
_Avoid_: Exchange rate, Kurs

### Clients and money

**Client**:
A buyer who takes meat on credit and pays later.
_Avoid_: Customer, Buyer

**Balance**:
A client's sales minus their payments; a positive balance means the client owes.
_Avoid_: Account, Ledger total

**Debt**:
A positive balance.
_Avoid_: Credit, Dolg

**Overpayment**:
A negative balance: the client has paid more than they were sold (Переплата).
_Avoid_: Credit balance, Advance

**Payment**:
Money a client pays toward their balance by bank, card or cash; it belongs to the client, not to a trip.
_Avoid_: Receipt, Income

**Trip payment**:
A payment that arrived with a trip's file (paid at the sale, bank or cash receipts); it belongs to that trip and is replaced together with it.
_Avoid_: File payment, Imported payment

**Client statement**:
A client's chronological sales and payments across all trips with a running balance (Выписка).
_Avoid_: Hisobot, Ledger report

**Trip summary**:
One trip's revenue, cost, profit and cost per kg by animal type.
_Avoid_: Trip report, Result sheet

### People

**Accountant**:
The person who prepares trips, records payments and maintains the client list; a user with Upload permission (Бухгалтер).
_Avoid_: Operator, Manager

**Admin**:
The one user who approves other users and grants their permissions.
_Avoid_: Owner, Superuser

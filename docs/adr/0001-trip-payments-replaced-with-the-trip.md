# Trip payments are replaced together with their trip

A payment belongs to a client, but a trip workbook may also carry payments (paid at the sale, bank and cash sheets). Those **trip payments** are linked to the trip and are deleted and recreated when the same trip number is uploaded again; payments entered in the bot or Mini App have no trip link and are never touched by a re-upload. We chose this so the accountant can keep one workbook per trip as his single source, at the cost that editing a trip payment elsewhere is lost on the next re-upload of that trip.

## Considered options

- **Payments never in the trip file** (the original MVP rule): no risk of losing edits, but the accountant already records receipts in his own workbook and rejected re-entering them.
- **Import payments once, then detach them**: a re-upload would then duplicate them or require matching, which we have no reliable key for.

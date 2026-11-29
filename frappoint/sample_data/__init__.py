"""Sample data for trying Frappoint and Vuna Hospitality on a new site.

Generated from Booking Desk Settings (the services sample) or Hospitality Settings (a hotel with
two weeks of history, and the services sample with it), and removed from either.

- Everything goes into its own company, "Frappoint Sample Company", set up by ERPNext like any
  other, so sample invoices, payments and ledger entries never mix with the real company's.
- Masters are created as documents; activity goes through the same services the desks use
  (bookings, check-in, charges, payments, night audit), so every count and ledger entry agrees.
- Every document inserted while generating is logged as a Sample Data Record. Removing deletes
  the company's transactions with ERPNext's Transaction Deletion Record, then the logged
  documents, then the company: exactly what the sample made, never anything else.
"""

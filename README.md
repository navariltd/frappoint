<div align="center">
	<img src="./frappoint/public/images/frappoint_logo.png" alt="Frappoint logo" height="180px" width="200px"/>
	<h2>Frappoint</h2>
	<p>Appointments, spa and hotel management on ERPNext</p>
</div>

Frappoint is a Frappe app for businesses that sell time with a person and a place, such as spas, salons and clinics, and for hotels. It runs inside ERPNext, so bookings, invoices, payments and stock use the same accounts, customers and items as the rest of the business.

**Documentation:** [Frappoint](https://docs.navari.co.ke/frappoint/introduction) (appointments, spa and setup) and [Vuna Hospitality](https://docs.navari.co.ke/vuna-hospitality/introduction) (hotel)

## Features

### Appointments and spa

- **Services, providers and rooms**: service types with several prices and durations, providers with shifts and time off (synced from Frappe HR leave), and rooms with capacity and couples sharing.
- **Slot-based availability**: a booking checks the provider, a suitable room and the service's buffers together, so the same time can't be sold twice.
- **Booking Desk** (`/booking_desk`): front-desk app for bookings, couple and group bookings, check-in, rescheduling, cancellation and checkout.
- **Customer portal** (`/portal`): customers browse services, book and pay online.
- **Payments and invoicing**: deposits or full payment through ERPNext payment gateways or at the desk; Sales Invoices on demand.
- **Coupons**, stock consumables, Google Calendar and Meet, SMS confirmations.
- **Sales Partner commission**: bill partners' commission to their Supplier.
- **Reports**: availability, demand, revenue per treatment, provider performance.

### Hospitality (Vuna Hospitality)

A hotel property management system, switched on in **Hospitality Settings**:

- properties, room types, rooms, rates, seasons, restrictions, packages and policies;
- reservations, group blocks and rooming lists, walk-ins, day use, overbooking and relocation;
- front desk, tape chart, preference-aware room assignment, check-in and check-out, guest register;
- guest profiles with preferences, suggestions and duplicate merging;
- guest folios, routing, cashier shifts, M-Pesa and foreign-currency cash, settlement into ERPNext Sales Invoices and receivables;
- spa appointments and POS bills charged to the room, service orders;
- housekeeping, maintenance, front office logs, night audit and hotel reports.

See the [Vuna Hospitality docs](https://docs.navari.co.ke/vuna-hospitality/introduction).

### Sample data

Generate a ready-made spa and hotel in a company of their own to try Frappoint, then remove them in one click.

## Requirements

- Frappe Framework 16
- ERPNext 16, Frappe HR (`hrms`) 16, Payments (`payments`) on `version-16`
- Python 3.14, Node.js 24

## Installation

### Frappe Cloud

<a href="https://cloud.frappe.io/marketplace/apps/frappoint" target="_blank">
	<picture>
		<source media="(prefers-color-scheme: dark)" srcset="https://frappe.io/files/try-on-fc-white.png">
		<img src="https://frappe.io/files/try-on-fc-black.png" alt="Try on Frappe Cloud" height="28" />
	</picture>
</a>

### Self-hosted

```bash
bench get-app erpnext --branch version-16
bench get-app hrms --branch version-16
bench get-app payments --branch version-16
bench get-app https://github.com/navariltd/frappoint
bench new-site frappoint.localhost
bench --site frappoint.localhost install-app frappoint
```

Then open `http://frappoint.localhost:8000/app/frappoint`. See [Installation](https://docs.navari.co.ke/frappoint/installation) and [Setting up](https://docs.navari.co.ke/frappoint/settting-up).

## Development

```bash
cd apps/frappoint
pre-commit install                       # ruff, prettier, eslint
cd booking_desk && yarn install && yarn dev   # or portal/
bench --site frappoint.localhost run-tests --app frappoint
```

See [Local development](https://docs.navari.co.ke/frappoint/local-development), [Architecture](https://docs.navari.co.ke/frappoint/developer-architecture) and the [API reference](https://docs.navari.co.ke/frappoint/api-reference).

## License

AGPL-3.0

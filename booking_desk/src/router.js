import { createRouter, createWebHistory } from "vue-router";
import { useAuthStore } from "./stores/auth";
import { HOTEL, SERVICES, useWorkspaceStore } from "./stores/workspace.store";
import { navigateTo } from "./utils";

// One component for the bookings list and a selected booking (a split view).
const HotelBookingsPage = () => import("@/pages/hotel/HotelBookings.vue");
// Likewise for the front desk and a selected stay, and for house accounts and a selected account's folios.
const HouseAccountsPage = () => import("@/pages/hotel/HouseAccounts.vue");
const GroupsPage = () => import("@/pages/hotel/Groups.vue");
const FrontDeskPage = () => import("@/pages/hotel/FrontDeskToday.vue");

const routes = [
	{
		// Sends each user to their workspace's home page (see the guard below).
		name: "Home",
		path: "/",
		meta: { requiresLogin: true },
	},
	{
		name: "Dashboard",
		path: "/today",
		component: () => import("@/pages/dashboard/Dashboard.vue"),
		meta: { requiresLogin: true, workspace: SERVICES },
	},
	{
		path: "/services",
		name: "Services",
		component: () => import("@/pages/services/Services.vue"),
		meta: { requiresLogin: false, workspace: SERVICES },
	},
	{
		name: "Login",
		path: "/login",
		meta: { external: true },
	},
	{
		name: "NewBooking",
		path: "/new_booking",
		component: () => import("@/pages/services/Services.vue"),
		meta: { requiresLogin: true, workspace: SERVICES },
	},
	{
		name: "GuestAssignment",
		path: "/guest_assignment",
		component: () => import("@/pages/booking/GuestAssignment.vue"),
		meta: { requiresLogin: true, workspace: SERVICES },
	},
	{
		name: "Checkout",
		path: "/checkout",
		component: () => import("@/components/booking/checkout/Checkout.vue"),
		meta: { requiresLogin: true, workspace: SERVICES },
	},
	{
		name: "Bookings",
		path: "/bookings",
		component: () => import("@/pages/bookings/Bookings.vue"),
		meta: { requiresLogin: true, workspace: SERVICES },
	},
	{
		name: "BookingDetails",
		path: "/bookings/:bookingId",
		component: () => import("@/pages/bookings/BookingDetails.vue"),
		meta: { requiresLogin: true, workspace: SERVICES },
	},
	{
		name: "AppointmentDetails",
		path: "/appointments/:appointmentId",
		component: () => import("@/pages/bookings/AppointmentDetails.vue"),
		meta: { requiresLogin: true, workspace: SERVICES },
	},
	{
		name: "FrontDeskToday",
		path: "/hotel/front-desk",
		component: FrontDeskPage,
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "FrontDeskStay",
		path: "/hotel/front-desk/:stayId",
		// The same page instance as today's list: the stay opens beside it.
		component: FrontDeskPage,
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "HotelStay",
		path: "/hotel/reservations/:stayId",
		component: () => import("@/pages/hotel/ReservationStay.vue"),
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "HotelFolios",
		path: "/hotel/folios/:stayId",
		component: () => import("@/pages/hotel/FolioWorkspace.vue"),
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "Cashier",
		path: "/hotel/cashier",
		component: () => import("@/pages/hotel/Cashier.vue"),
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "HotelHouseAccounts",
		path: "/hotel/house-accounts",
		component: HouseAccountsPage,
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "HotelHouseAccountFolios",
		path: "/hotel/house-accounts/:accountId",
		// The same page instance as the list: the account's folios open beside it.
		component: HouseAccountsPage,
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "HotelGroups",
		path: "/hotel/groups",
		component: GroupsPage,
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "HotelGroup",
		path: "/hotel/groups/:blockId",
		// The same page instance as the list: the block opens beside it.
		component: GroupsPage,
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "HotelServiceOrders",
		path: "/hotel/service-orders",
		component: () => import("@/pages/hotel/ServiceOrders.vue"),
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "HotelFrontOffice",
		path: "/hotel/front-office",
		component: () => import("@/pages/hotel/FrontOffice.vue"),
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "HousekeepingBoard",
		path: "/hotel/housekeeping",
		component: () => import("@/pages/hotel/HousekeepingBoard.vue"),
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "GuestHistory",
		path: "/hotel/guest-history",
		component: () => import("@/pages/hotel/GuestHistory.vue"),
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "TapeChart",
		path: "/hotel/tape-chart",
		component: () => import("@/pages/hotel/TapeChart.vue"),
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "RatesRestrictions",
		path: "/hotel/rates",
		component: () => import("@/pages/hotel/RatesRestrictions.vue"),
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "NightAudit",
		path: "/hotel/night-audit",
		component: () => import("@/pages/hotel/NightAudit.vue"),
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "HotelBookings",
		path: "/hotel/bookings",
		component: HotelBookingsPage,
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "NewReservation",
		path: "/hotel/reservations/new",
		component: () => import("@/pages/hotel/NewReservation.vue"),
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "HotelBooking",
		path: "/hotel/bookings/:bookingId",
		// The same page instance as the list, so the list keeps its search and scroll while the
		// selected booking opens beside it.
		component: HotelBookingsPage,
		meta: { requiresLogin: true, workspace: HOTEL },
	},
	{
		name: "Forbidden",
		path: "/forbidden",
		component: () => import("@/pages/Forbidden.vue"),
		meta: { requiresLogin: true },
	},
];

const router = createRouter({
	history: createWebHistory("/booking_desk"),
	routes,
});

router.beforeEach(async (to) => {
	const auth = useAuthStore();
	await auth.refreshUser?.();

	// The services catalog is public; everything else needs a login.
	if (!auth.isLoggedIn) {
		if (to.meta.requiresLogin) {
			navigateTo("Login", { redirect: `booking_desk${to.fullPath}` });
			return false;
		}
		return true;
	}

	const workspace = useWorkspaceStore();
	await workspace.ready();
	const home = workspace.available.length ? workspace.homeRoute() : { name: "Forbidden" };

	if (to.name === "Home" || to.name === "Login") return home;
	if (to.name === "Forbidden") return true;

	// A page belongs to one workspace; users without that workspace can't open it.
	if (to.meta.workspace && !workspace.can(to.meta.workspace)) return { name: "Forbidden" };
	if (to.meta.workspace) workspace.setActive(to.meta.workspace);
	return true;
});

export default router;

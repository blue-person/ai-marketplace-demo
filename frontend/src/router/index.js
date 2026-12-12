// Import libraries
import { createRouter, createWebHistory } from "vue-router";

// Import modules
import { session } from "@/session";
import HomeView from "@/views/HomeView.vue";
import LoginView from "@/views/LoginView.vue";
import RegisterView from "@/views/RegisterView.vue";
import PrivacyView from "@/views/PrivacyView.vue";
import VerifyEmailView from "@/views/VerifyEmailView.vue";
import PasswordView from "@/views/PasswordView.vue";
import ForgotPasswordView from "@/views/ForgotPasswordView.vue";
import ResetPasswordView from "@/views/ResetPasswordView.vue";
import DashboardView from "@/views/DashboardView.vue";
import DirectoryView from "@/views/DirectoryView.vue";
import CreditView from "@/views/CreditView.vue";
import AdminView from "@/views/AdminView.vue";
import AgentsView from "@/views/AgentsView.vue";
import ExecutionsView from "@/views/ExecutionsView.vue";
import SchedulesView from "@/views/SchedulesView.vue";

// Router with the pages and their access rules
const router = createRouter({
	history: createWebHistory(),
	routes: [
		{ path: "/", name: "home", component: HomeView },
		{ path: "/login", name: "login", component: LoginView, meta: { guest_only: true } },
		{ path: "/register", name: "register", component: RegisterView, meta: { guest_only: true } },
		{ path: "/privacy", name: "privacy", component: PrivacyView },
		{
			path: "/forgot-password",
			name: "forgot_password",
			component: ForgotPasswordView,
			meta: { guest_only: true },
		},
		{
			path: "/reset-password",
			name: "reset_password",
			component: ResetPasswordView,
			meta: { guest_only: true },
		},
		{ path: "/verify", name: "verify", component: VerifyEmailView, meta: { guest_only: true } },
		{ path: "/password", name: "password", component: PasswordView, meta: { requires_session: true } },
		{ path: "/directory", name: "directory", component: DirectoryView, meta: { requires_session: true } },
		{ path: "/dashboard", name: "dashboard", component: DashboardView, meta: { requires_session: true } },
		{ path: "/credit", name: "credit", component: CreditView, meta: { requires_session: true } },
		{ path: "/agents", name: "agents", component: AgentsView, meta: { requires_session: true } },
		{
			path: "/executions",
			name: "executions",
			component: ExecutionsView,
			meta: { requires_session: true, roles: ["developer", "company"] },
		},
		{
			path: "/schedules",
			name: "schedules",
			component: SchedulesView,
			meta: { requires_session: true, roles: ["developer", "company"] },
		},

		// Role check only saves a click the backend still decides
		{ path: "/admin", name: "admin", component: AdminView, meta: { requires_session: true, roles: ["admin"] } },
	],
});

// Guard that checks the session and the role for each page
router.beforeEach((to) => {
	if (!to.meta.requires_session) return true;
	if (!session.is_active()) return { name: "login" };
	if (to.meta.roles && !to.meta.roles.includes(session.user.role)) return { name: "home" };
	return true;
});

export default router;

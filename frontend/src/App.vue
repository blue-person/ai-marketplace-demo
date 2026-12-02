<script setup>
// Import libraries
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";

// Import modules
import { session } from "@/session";
import { api } from "@/api";
import SignedInNotice from "@/views/SignedInNotice.vue";

// Router and current route
const router = useRouter();
const route = useRoute();

// Case name shown in the navbar until the backend answers
const case_name = ref("Project");

// Guest pages are hidden while a session is open
const blocked = computed(() => route.meta.guest_only && session.user);

// Load the case name from the backend when the app starts
onMounted(async () => {
	try {
		// Keep the generic name when the backend does not answer
		case_name.value = (await api("/config")).name;
	} catch {}
});

// Sign out and return to the home page
async function sign_out() {
	await session.sign_out();
	router.push({ name: "home" });
}
</script>

<template>
	<!-- Top navigation bar -->
	<nav class="navbar navbar-expand navbar-dark bg-dark mb-4">
		<div class="container">
			<RouterLink class="navbar-brand" to="/">{{ case_name }}</RouterLink>

			<!-- Menu links shown by session and role -->
			<ul class="navbar-nav me-auto">
				<li class="nav-item" v-if="session.user">
					<RouterLink class="nav-link" to="/dashboard">Dashboard</RouterLink>
				</li>
				<li class="nav-item" v-if="session.user">
					<RouterLink class="nav-link" to="/directory">Directory</RouterLink>
				</li>
				<li class="nav-item" v-if="session.user">
					<RouterLink class="nav-link" to="/credit">Credit</RouterLink>
				</li>
				<li class="nav-item" v-if="session.user">
					<RouterLink class="nav-link" to="/agents">Agents</RouterLink>
				</li>
				<li class="nav-item" v-if="session.user && ['developer', 'company'].includes(session.user.role)">
					<RouterLink class="nav-link" to="/executions">Executions</RouterLink>
				</li>
				<li class="nav-item" v-if="session.user && ['developer', 'company'].includes(session.user.role)">
					<RouterLink class="nav-link" to="/schedules">Schedules</RouterLink>
				</li>
				<li class="nav-item" v-if="session.user">
					<RouterLink class="nav-link" to="/password">Password</RouterLink>
				</li>
				<li class="nav-item" v-if="session.user && session.user.role === 'admin'">
					<RouterLink class="nav-link" to="/admin">Admin</RouterLink>
				</li>
			</ul>
			<div v-if="session.user" class="d-flex align-items-center gap-3 text-white">
				<span>{{ session.user.name }} ({{ session.user.role }})</span>
				<button class="btn btn-outline-light btn-sm" @click="sign_out">Sign out</button>
			</div>
			<div v-else class="d-flex gap-2">
				<RouterLink class="btn btn-outline-light btn-sm" to="/login">Sign in</RouterLink>
				<RouterLink class="btn btn-light btn-sm" to="/register">Sign up</RouterLink>
			</div>
		</div>
	</nav>

	<!-- Page content or the notice for a blocked page -->
	<main class="container">
		<SignedInNotice v-if="blocked" />
		<RouterView v-else />
	</main>
</template>

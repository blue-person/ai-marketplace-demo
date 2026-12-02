<script setup>
// Import libraries
import { ref } from "vue";
import { useRoute, useRouter } from "vue-router";

// Import modules
import { api } from "@/api";
import { session } from "@/session";

// Route for the expired notice and router for the redirect
const route = useRoute();
const router = useRouter();

// Form values and the error of the last sign in
const email = ref("");
const password = ref("");
const error = ref("");
const error_title = ref("");

// Sign in and open the dashboard after storing the user
async function login() {
	error.value = "";
	error_title.value = "";
	try {
		const data = await api("/auth/login", {
			method: "POST",
			body: { email: email.value, password: password.value },
		});
		session.start(data.user);
		router.push({ name: "dashboard" });
	} catch (e) {
		error.value = e.message;
		error_title.value = e.title;
	}
}
</script>

<template>
	<div class="col-md-5">
		<h1 class="h3 mb-3">Sign in</h1>

		<!-- Sign in form -->
		<form @submit.prevent="login">
			<div class="mb-3">
				<label class="form-label" for="email">Email</label>
				<input id="email" v-model="email" type="text" class="form-control" autocomplete="username" />
			</div>
			<div class="mb-3">
				<label class="form-label" for="password">Password</label>
				<input
					id="password"
					v-model="password"
					type="password"
					class="form-control"
					autocomplete="current-password"
				/>
			</div>
			<div v-if="route.query.expired && !error" class="alert alert-warning py-2">
				Your session expired. Please sign in again.
			</div>
			<div v-if="error" class="alert alert-danger py-2">
				<strong v-if="error_title" class="d-block">{{ error_title }}</strong>
				{{ error }}
			</div>
			<button class="btn btn-dark">Sign in</button>
			<p class="mt-3">
				<RouterLink :to="{ name: 'forgot_password' }">Forgot your password?</RouterLink>
			</p>
		</form>
	</div>
</template>

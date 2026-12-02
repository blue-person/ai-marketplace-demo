<script setup>
// Import libraries
import { onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";

// Import modules
import { api } from "@/api";

// Route and router for reading and clearing the token
const route = useRoute();
const router = useRouter();

// Reset token and the password rules
const token = ref("");
const password_rules = ref("");

// Form values and feedback of the reset
const form = ref({ new_password: "", repeat_password: "" });
const message = ref("");
const error = ref("");

// Move the token out of the URL and keep it only in memory
onMounted(async () => {
	token.value = route.hash.slice(1);
	await router.replace({ path: route.path });
	try {
		password_rules.value = (await api("/config")).password_rules;
	} catch (e) {
		error.value = e.message;
	}
});

// The repeat field catches typos and the backend checks the password rules
async function reset_password() {
	message.value = "";
	error.value = "";
	if (form.value.new_password !== form.value.repeat_password) {
		error.value = "The passwords do not match.";
		return;
	}
	try {
		const body = { token: token.value, new_password: form.value.new_password };
		message.value = (await api("/auth/reset-password", { method: "POST", body })).message;
		form.value = { new_password: "", repeat_password: "" };
		token.value = "";
	} catch (e) {
		error.value = e.message;
	}
}
</script>

<template>
	<div class="col-md-6">
		<h1 class="h3 mb-3">Choose a new password</h1>
		<div v-if="message" class="alert alert-success py-2">
			{{ message }} <RouterLink :to="{ name: 'login' }">Go to sign in</RouterLink>
		</div>

		<!-- Form to choose the new password -->
		<form v-else @submit.prevent="reset_password">
			<div class="mb-3">
				<label class="form-label" for="new_password">New password</label>
				<input
					id="new_password"
					v-model="form.new_password"
					type="password"
					class="form-control"
					autocomplete="new-password"
					aria-describedby="password_rules"
				/>
				<div id="password_rules" class="form-text">{{ password_rules }}</div>
			</div>
			<div class="mb-3">
				<label class="form-label" for="repeat_password">Repeat the new password</label>
				<input
					id="repeat_password"
					v-model="form.repeat_password"
					type="password"
					class="form-control"
					autocomplete="new-password"
				/>
			</div>
			<div v-if="error" class="alert alert-danger py-2">{{ error }}</div>
			<button class="btn btn-dark">Change password</button>
			<p class="mt-3">
				<RouterLink :to="{ name: 'forgot_password' }">Ask for a new link</RouterLink>
			</p>
		</form>
	</div>
</template>

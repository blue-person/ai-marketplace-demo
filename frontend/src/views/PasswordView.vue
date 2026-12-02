<script setup>
// Import libraries
import { onMounted, ref } from "vue";

// Import modules
import { api } from "@/api";

// Password rules and the form values
const password_rules = ref("");
const form = ref({ current_password: "", new_password: "", repeat_password: "" });

// Feedback from the last action
const message = ref("");
const error = ref("");

// Load the password rules from the backend when the page opens
onMounted(async () => {
	try {
		password_rules.value = (await api("/config")).password_rules;
	} catch (e) {
		error.value = e.message;
	}
});

// The repeat field catches typos and the backend checks the password rules
async function change_password() {
	message.value = "";
	error.value = "";
	if (form.value.new_password !== form.value.repeat_password) {
		error.value = "The new passwords do not match.";
		return;
	}
	try {
		const body = { current_password: form.value.current_password, new_password: form.value.new_password };
		message.value = (await api("/auth/change-password", { method: "POST", body })).message;
		form.value = { current_password: "", new_password: "", repeat_password: "" };
	} catch (e) {
		error.value = e.message;
	}
}
</script>

<template>
	<div class="col-md-6">
		<h1 class="h3 mb-3">Change password</h1>

		<!-- Form to change the password -->
		<form @submit.prevent="change_password">
			<div class="mb-3">
				<label class="form-label" for="current_password">Current password</label>
				<input
					id="current_password"
					v-model="form.current_password"
					type="password"
					class="form-control"
					autocomplete="current-password"
				/>
			</div>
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
			<div v-if="message" class="alert alert-success py-2">{{ message }}</div>
			<div v-if="error" class="alert alert-danger py-2">{{ error }}</div>
			<button class="btn btn-dark">Change password</button>
		</form>
	</div>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { api } from "@/api";

const password_rules = ref("");
const form = ref({ current_password: "", new_password: "", repeat_password: "" });
const message = ref("");
const error = ref("");

onMounted(async () => {
	try {
		password_rules.value = (await api("/config")).password_rules;
	} catch (e) {
		error.value = e.message;
	}
});

// The repeated field only helps to catch a typing mistake, and the backend decides if the password is valid.
async function change_password() {
	message.value = "";
	error.value = "";
	if (form.value.new_password !== form.value.repeat_password) {
		error.value = "The two new passwords are not the same.";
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

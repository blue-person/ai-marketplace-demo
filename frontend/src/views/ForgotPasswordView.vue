<script setup>
// Import libraries
import { ref } from "vue";

// Import modules
import { api } from "@/api";

// Form value and feedback of the request
const email = ref("");
const message = ref("");
const error = ref("");

// Show one answer for every address so accounts are not revealed
async function ask() {
	message.value = "";
	error.value = "";
	try {
		message.value = (await api("/auth/forgot-password", { method: "POST", body: { email: email.value } })).message;
	} catch (e) {
		error.value = e.message;
	}
}
</script>

<template>
	<div class="col-md-5">
		<h1 class="h3 mb-3">Forgot your password?</h1>

		<!-- Form with the email to send the link to -->
		<form @submit.prevent="ask">
			<div class="mb-3">
				<label class="form-label" for="email">Email</label>
				<input id="email" v-model="email" type="email" class="form-control" autocomplete="email" />
				<div class="form-text">The link works once and expires in 10 minutes.</div>
			</div>
			<div v-if="message" class="alert alert-info py-2">{{ message }}</div>
			<div v-if="error" class="alert alert-danger py-2">{{ error }}</div>
			<button class="btn btn-dark">Send the link</button>
		</form>
	</div>
</template>

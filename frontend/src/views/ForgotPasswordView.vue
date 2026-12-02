<script setup>
import { ref } from "vue";
import { api } from "@/api";

const email = ref("");
const message = ref("");
const error = ref("");

// The answer is the same for every address, so the page never says if the account exists.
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

<script setup>
// Import libraries
import { onMounted, ref } from "vue";

// Import modules
import { api } from "@/api";
import { session } from "@/session";

// Account data and the profile form
const account = ref(null);
const name = ref("");

// Results of the actions on this page
const message = ref("");
const service = ref(null);
const new_api_key = ref("");
const error = ref("");

// Load the signed in account when the page opens
onMounted(async () => {
	try {
		account.value = (await api(`/accounts/${session.user.id}`)).account;
		name.value = account.value.name;
	} catch (e) {
		error.value = e.message;
	}
});

// Save the profile name and update the stored session
async function save_profile() {
	message.value = "";
	error.value = "";
	try {
		account.value = (
			await api(`/accounts/${session.user.id}`, { method: "PUT", body: { name: name.value } })
		).account;
		session.start({ ...session.user, name: account.value.name });
		message.value = "Your profile was updated.";
	} catch (e) {
		error.value = e.message;
	}
}

// Ask for confirmation then create a new API key
async function regenerate_key() {
	message.value = "";
	error.value = "";
	new_api_key.value = "";
	if (!confirm("Your current key will stop working. Create a new one?")) return;
	try {
		const data = await api(`/accounts/${session.user.id}/api-key`, { method: "POST" });
		new_api_key.value = data.api_key;
		account.value.api_key_prefix = data.api_key_prefix;
	} catch (e) {
		error.value = e.message;
	}
}

// Ask the backend for the status of the AI service
async function check_external_api() {
	error.value = "";
	service.value = null;
	try {
		service.value = await api("/external-api/status");
	} catch (e) {
		error.value = e.message;
	}
}
</script>

<template>
	<div class="col-lg-8">
		<h1 class="h3">Dashboard</h1>
		<p v-if="account">
			Welcome, {{ account.name }}. Your role is <strong>{{ account.role }}</strong>.
		</p>

		<h2 class="h5 mt-4">Referrals and API key</h2>

		<!-- Referral code and the API key actions -->
		<p v-if="account && account.referral_code">
			Your referral code is <code>{{ account.referral_code }}</code>
		</p>
		<p v-if="account && account.api_key_prefix">
			Current API key starts with <code>{{ account.api_key_prefix }}</code>
		</p>
		<button v-if="account && account.api_key_prefix" class="btn btn-outline-dark btn-sm" @click="regenerate_key">
			Create a new API key
		</button>
		<div v-if="new_api_key" class="alert alert-warning py-2 mt-3">
			Here is your new key, copy it now. If you lose it, you can create another one.
			<code>{{ new_api_key }}</code>
		</div>

		<h2 class="h5 mt-4">My profile</h2>

		<!-- Form to change the profile name -->
		<form class="d-flex gap-2 mb-3" @submit.prevent="save_profile">
			<input v-model="name" class="form-control" />
			<button class="btn btn-dark">Save</button>
		</form>
		<div v-if="message" class="alert alert-success py-2">{{ message }}</div>

		<!-- Check of the AI service status -->
		<h2 class="h5 mt-4">AI service</h2>
		<button class="btn btn-outline-dark btn-sm" @click="check_external_api">Check the status</button>
		<div v-if="error" class="alert alert-danger py-2 mt-3">{{ error }}</div>
		<div v-if="service" class="alert py-2 mt-3" :class="service.available ? 'alert-success' : 'alert-warning'">
			{{ service.message }}
		</div>
	</div>
</template>

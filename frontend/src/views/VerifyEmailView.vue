<script setup>
import { onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "@/api";

const route = useRoute();
const router = useRouter();
const message = ref("");
const error = ref("");
const email = ref("");
const resent = ref("");

// The token is in the part after the #, which the browser never sends to a server.
onMounted(async () => {
	const token = route.hash.slice(1);
	await router.replace({ path: route.path });
	try {
		message.value = (await api("/auth/verify-email", { method: "POST", body: { token } })).message;
	} catch (e) {
		error.value = e.message;
	}
});

async function resend() {
	resent.value = "";
	try {
		resent.value = (
			await api("/auth/resend-verification", { method: "POST", body: { email: email.value } })
		).message;
	} catch (e) {
		resent.value = e.message;
	}
}
</script>

<template>
	<div class="col-md-6">
		<h1 class="h3 mb-3">Email verification</h1>
		<div v-if="message" class="alert alert-success py-2">{{ message }}</div>
		<template v-if="error">
			<div class="alert alert-danger py-2">{{ error }}</div>
			<form @submit.prevent="resend">
				<div class="mb-3">
					<label class="form-label" for="email">Send a new link to</label>
					<input id="email" v-model="email" type="email" class="form-control" autocomplete="email" />
				</div>
				<div v-if="resent" class="alert alert-info py-2">{{ resent }}</div>
				<button class="btn btn-dark">Send a new link</button>
			</form>
		</template>
	</div>
</template>

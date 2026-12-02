<script setup>
import { onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "@/api";
import { session } from "@/session";

const route = useRoute();
const router = useRouter();
const token = ref("");
const password_rules = ref("");
const form = ref({ new_password: "", repeat_password: "" });
const message = ref("");
const error = ref("");

// The token is in the part after the #, which the browser never sends to a server, and it stays only in memory.
onMounted(async () => {
	token.value = route.hash.slice(1);
	await router.replace({ path: route.path });
	try {
		password_rules.value = (await api("/config")).password_rules;
	} catch (e) {
		error.value = e.message;
	}
});

// The repeated field only helps to catch a typing mistake, and the backend decides if the password is valid.
async function reset_password() {
	message.value = "";
	error.value = "";
	if (form.value.new_password !== form.value.repeat_password) {
		error.value = "The two passwords are not the same.";
		return;
	}
	try {
		const body = { token: token.value, new_password: form.value.new_password };
		const result = await api("/auth/reset-password", { method: "POST", body });
		message.value = result.message;
		if (result.signed_out) session.forget();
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
		<template v-else>
			<div v-if="session.user" class="alert alert-warning py-2">
				A session of {{ session.user.name }} is open in this browser. It will be closed when you change this
				password.
			</div>
			<form @submit.prevent="reset_password">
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
		</template>
	</div>
</template>

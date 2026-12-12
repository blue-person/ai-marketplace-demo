<script setup>
// Import libraries
import { onMounted, ref } from "vue";

// Import modules
import { api } from "@/api";

// Account types and countries that the backend decides
const roles = ref([]);
const countries = ref([]);

// Password rules shown under the password field
const password_rules = ref("");

// Form values for the sign up
const form = ref({
	name: "",
	email: "",
	password: "",
	role: "",
	organization: "",
	country: "",
	referral_code: "",
	accepted_terms: false,
});

// Result and error of the sign up
const result = ref(null);
const error = ref("");

// Load the options of the form when the page opens
onMounted(async () => {
	try {
		const config = await api("/config");
		roles.value = config.registration_roles;
		countries.value = config.countries;
		password_rules.value = config.password_rules;
		if (roles.value.length) form.value.role = roles.value[0].key;
	} catch (e) {
		error.value = e.message;
	}
});

// Send the sign up and clear the password after it is sent
async function register() {
	error.value = "";
	try {
		result.value = await api("/auth/register", { method: "POST", body: form.value });
		form.value.password = "";
	} catch (e) {
		error.value = e.message;
	}
}
</script>

<template>
	<div class="col-md-6">
		<h1 class="h3 mb-3">Sign up</h1>
		<div v-if="result" class="alert alert-success">
			<h2 class="alert-heading h5">{{ result.title }}</h2>
			<p class="mb-0">{{ result.message }}</p>
		</div>

		<!-- Sign up form with the optional fields last -->
		<form v-else @submit.prevent="register">
			<div class="mb-3">
				<label class="form-label" for="name">Name</label>
				<input id="name" v-model="form.name" class="form-control" />
			</div>
			<div class="mb-3">
				<label class="form-label" for="email">Email</label>
				<input id="email" v-model="form.email" type="email" class="form-control" autocomplete="email" />
			</div>
			<div class="mb-3">
				<label class="form-label" for="password">Password</label>
				<input
					id="password"
					v-model="form.password"
					type="password"
					class="form-control"
					autocomplete="new-password"
					aria-describedby="password_rules"
				/>
				<div id="password_rules" class="form-text">{{ password_rules }}</div>
			</div>
			<div class="mb-3">
				<label class="form-label" for="role">Account type</label>
				<select id="role" v-model="form.role" class="form-select">
					<option v-for="role in roles" :key="role.key" :value="role.key">{{ role.label }}</option>
				</select>
			</div>
			<hr class="my-4" />
			<p class="text-muted mb-1">The fields below are optional.</p>
			<p class="text-muted">Filling them in helps us review your account faster.</p>
			<div class="mb-3">
				<label class="form-label" for="organization">Organization (optional)</label>
				<input id="organization" v-model="form.organization" class="form-control" />
			</div>
			<div class="mb-3">
				<label class="form-label" for="country">Country (optional)</label>
				<select id="country" v-model="form.country" class="form-select">
					<option value="">Select a country</option>
					<option v-for="country in countries" :key="country.code" :value="country.code">
						{{ country.name }}
					</option>
				</select>
			</div>
			<div class="mb-3">
				<label class="form-label" for="referral_code">Referral code (optional)</label>
				<input id="referral_code" v-model="form.referral_code" class="form-control" autocomplete="off" />
			</div>

			<!-- The backend refuses the sign up without this answer -->
			<div class="form-check mb-3">
				<input
					id="accepted_terms"
					v-model="form.accepted_terms"
					type="checkbox"
					class="form-check-input"
					required
				/>
				<label class="form-check-label" for="accepted_terms">
					I have read and accept the
					<RouterLink :to="{ name: 'privacy' }" target="_blank">privacy notice</RouterLink>
				</label>
			</div>
			<div v-if="error" class="alert alert-danger py-2">{{ error }}</div>
			<button class="btn btn-dark">Sign up</button>
		</form>
	</div>
</template>

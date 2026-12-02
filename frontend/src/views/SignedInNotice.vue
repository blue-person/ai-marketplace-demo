<script setup>
import { session } from "@/session";

// Ending the session is the only way forward, so the page that was asked for opens right after it.
async function sign_out() {
	await session.sign_out();
}
</script>

<template>
	<div class="col-md-6">
		<h1 class="h3 mb-3">You are already signed in as {{ session.user.name }}</h1>
		<p>
			This page is only for people who are signed out. Sign out to continue. If you came from a link in an email,
			the link will still work afterwards.
		</p>
		<div class="d-flex gap-2">
			<button class="btn btn-dark" @click="sign_out">Sign out and continue</button>
			<RouterLink class="btn btn-outline-dark" :to="{ name: 'dashboard' }">Go to my dashboard</RouterLink>
		</div>
	</div>
</template>

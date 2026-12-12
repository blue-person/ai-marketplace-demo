<script setup>
// Import libraries
import { onMounted, ref } from "vue";

// Import modules
import { api } from "@/api";

// Version and contact that the backend decides
const version = ref("");
const contact = ref("");

// Load the version and the contact when the page opens
onMounted(async () => {
	try {
		const config = await api("/config");
		version.value = config.privacy_notice_version;
		contact.value = config.privacy_contact;
	} catch {}
});
</script>

<template>
	<div class="col-lg-8">
		<h1 class="h3">Privacy notice</h1>
		<p v-if="version" class="text-body-secondary">Version {{ version }}</p>

		<h2 class="h5 mt-4">Who is responsible</h2>
		<p>
			AI Agent Marketplace is a project of the Software Security course at Universidad de La Sabana. The team that
			runs it is responsible for the treatment of your personal data.
		</p>
		<ul class="list-unstyled">
			<li>Address: Campus del Puente del Común, Km 7, Autopista Norte de Bogotá, Chía, Cundinamarca, Colombia</li>
			<li>Phone: +57 601 861 5555</li>
			<li v-if="contact">Email: {{ contact }}</li>
		</ul>

		<h2 class="h5 mt-4">What data is kept and why</h2>
		<ul>
			<li>Your name, email, account type, organization and country, to create and run your account.</li>
			<li>A hash of your password. The password itself is never stored.</li>
			<li>
				Your credit movements, agents, runs and scheduled runs, with the text you send to an agent and its
				answer, to provide the service.
			</li>
			<li>
				A record of security events such as sign ins, failed attempts and changes. Each record keeps the IP
				address and the browser text of the request, to protect accounts and to investigate misuse.
			</li>
		</ul>
		<p>Organization and country are optional.</p>

		<h2 class="h5 mt-4">Who can see it</h2>
		<p>
			Administrators can read your account data and the security records. Other signed in users see your name and
			account type in the directory. The text you send to an agent is passed to the AI service that answers it.
			Your data is not sold and is not used for advertising.
		</p>

		<h2 class="h5 mt-4">How long it is kept</h2>
		<p>
			Account data is kept while the account exists. Security records are kept for as long as security needs them
			and the application cannot change or delete them.
		</p>

		<h2 class="h5 mt-4">Your rights</h2>
		<p>
			You can know, update and correct your data, ask for proof of your authorization, ask how your data was used,
			revoke the authorization, ask for deletion and complain to the Superintendencia de Industria y Comercio.
			Write to the contact above. The team answers a query in 10 business days and a claim in 15 business days,
			and evaluates each request under Law 1581 of 2012 of Colombia.
		</p>

		<h2 class="h5 mt-4">Your authorization</h2>
		<p>By ticking the box when you sign up, you authorize this treatment of your data for the purposes above.</p>
	</div>
</template>

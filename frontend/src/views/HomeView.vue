<template>
	<div class="col-lg-8">
		<h1 class="h3">AI Agent Marketplace</h1>
		<p>
			A platform where developers publish artificial intelligence agents and companies run them and pay for each
			run, with the balance shown in USD.
		</p>
		<ul>
			<li>Sign up, verify your email and wait for the approval of your account</li>
			<li>Browse the catalog of approved agents and run them from the page or with your API key</li>
			<li>Schedule runs that repeat or that start when your balance reaches a level</li>
			<li>Send credit to other accounts and read the history of every movement</li>
		</ul>
		<p>
			<RouterLink :to="{ name: 'login' }">Sign in</RouterLink> or
			<RouterLink :to="{ name: 'register' }">create an account</RouterLink>.
		</p>
	</div>
</template>

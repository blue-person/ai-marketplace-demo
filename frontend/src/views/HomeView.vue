<template>
	<div class="col-lg-8">
		<h1 class="h3">AI Agent Marketplace</h1>
		<p>A platform where developers publish AI agents and companies run them, paying for each run in USD.</p>

		<!-- Features that a visitor can use after signing in -->
		<ul>
			<li>Sign up, verify your email and wait for your account to be approved</li>
			<li>Browse the approved agents and run them here or with your API key</li>
			<li>Schedule runs that repeat or start when your balance reaches a level</li>
			<li>Send credit to other accounts and see all your movements</li>
		</ul>
		<p>
			<RouterLink :to="{ name: 'login' }">Sign in</RouterLink> or
			<RouterLink :to="{ name: 'register' }">create an account</RouterLink>.
		</p>
		<p class="small"><RouterLink :to="{ name: 'privacy' }">Privacy notice</RouterLink></p>
	</div>
</template>
